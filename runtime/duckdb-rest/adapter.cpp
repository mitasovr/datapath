#define DUCKDB_EXTENSION_NAME rest
#define DUCKDB_V2_API_ALLOW_UNSTABLE 1
#include "duckdb_extension_v2.h"

#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <vector>

DUCKDB_EXTENSION_EXTERN

using Text = duckdb_v2_str;
using Error = duckdb_v2_error_info_handle;
using Context = duckdb_v2_context_handle;
using Expression = duckdb_v2_expression_handle;
static_assert(sizeof(idx_t) == sizeof(size_t));

struct Plan;
struct Scan;
struct Predicate {
    size_t column;
    Text value;
};
extern "C" {
char *rest_bind(Text, Plan **, size_t *);
char *rest_column(const Plan *, size_t, Text *, Text *);
char *rest_start(const Plan *, const Predicate *, size_t, Scan **);
char *rest_next(Scan *, size_t, size_t *);
Text rest_cell(const Scan *, size_t);
void rest_plan_free(Plan *);
void rest_scan_free(Scan *);
void rest_error_free(char *);
}

namespace {
// DuckDB callbacks have a live error slot. Nested API calls use separate,
// caller-owned error handles. Never throw an exception through either ABI.
struct Failure {
    Error info = nullptr;
    ~Failure() { duckdb_v2_error_info_destroy(&info); }
    void check(DUCKDB_V2_ERROR code) {
        if (code == DUCKDB_V2_ERROR_NONE) return;
        Text text{};
        duckdb_v2_error_info_get_text(info, &text);
        throw std::runtime_error(text.ptr ? std::string(text.ptr, text.len) : "DuckDB API error");
    }
};

#define CALL(function, ...) failure.check(duckdb_v2_##function(__VA_ARGS__, &failure.info))

void check_rest(char *message) {
    if (!message) return;
    std::unique_ptr<char, decltype(&rest_error_free)> owner(message, rest_error_free);
    throw std::runtime_error(message);
}

template <class Callback> void run(Error *err, Callback callback) noexcept {
    try {
        Failure failure;
        callback(failure);
    } catch (const std::exception &ex) {
        Text message{ex.what(), std::char_traits<char>::length(ex.what())};
        duckdb_v2_error_info_set_code(*err, DUCKDB_V2_ERROR_INPUT_INVALID);
        duckdb_v2_error_info_set_text(*err, &message);
    } catch (...) {
        duckdb_v2_error_info_set_code(*err, DUCKDB_V2_ERROR_INPUT_INVALID);
    }
}

struct Type {
    duckdb_v2_logical_type_handle handle = nullptr;
    ~Type() { duckdb_v2_logical_type_destroy(&handle); }
};
struct Value {
    duckdb_v2_value_handle handle = nullptr;
    ~Value() { duckdb_v2_value_destroy(&handle); }
};
struct Binding {
    Plan *plan = nullptr;
    size_t count = 0;
    std::map<size_t, std::string> predicates;
    ~Binding() { rest_plan_free(plan); }
};

void bind_table(duckdb_v2_function_bind_info_handle info,
                duckdb_v2_table_function_bind_info_handle result, Context context, Error *err) {
    run(err, [&](Failure &failure) {
        duckdb_v2_factory_handle factory;
        CALL(context_get_factory, context, &factory);
        Value arg;
        CALL(function_bind_get_arg_value, info, 0, &arg.handle);
        Text table;
        CALL(value_get_varchar, arg.handle, &table);
        auto binding = std::make_unique<Binding>();
        check_rest(rest_bind(table, &binding->plan, &binding->count));
        for (size_t i = 0; i < binding->count; ++i) {
            Text name, kind;
            check_rest(rest_column(binding->plan, i, &name, &kind));
            Type type;
            CALL(factory_create_type_from_text, factory, &kind, &type.handle);
            CALL(table_function_bind_add_result_column, result, &name, type.handle);
        }
        duckdb_v2_opaque data{binding.get(), [](void *p) { delete static_cast<Binding *>(p); }, nullptr};
        CALL(function_bind_set_bind_data, info, &data);
        binding.release();
    });
}

void pushdown(duckdb_v2_table_function_filter_pushdown_info_handle info, Context, Error *err) {
    run(err, [&](Failure &failure) {
        void *ptr;
        CALL(table_function_filter_pushdown_get_bind_data, info, &ptr);
        auto &predicates = static_cast<Binding *>(ptr)->predicates;
        predicates.clear();
        idx_t count;
        CALL(table_function_filter_pushdown_get_filter_count, info, &count);
        // Only take top-level column = constant hints. Do not accept/remove
        // predicates: DuckDB must re-evaluate them even if the API ignores one.
        for (idx_t i = 0; i < count; ++i) {
            Expression expr, lhs, rhs;
            CALL(table_function_filter_pushdown_get_filter, info, i, &expr);
            DUCKDB_V2_EXPRESSION_TYPE op, left, right;
            CALL(expression_get_type, expr, &op);
            if (op != DUCKDB_V2_EXPRESSION_TYPE_COMPARE_EQUAL) continue;
            CALL(expression_get_child, expr, 0, &lhs);
            CALL(expression_get_child, expr, 1, &rhs);
            CALL(expression_get_type, lhs, &left);
            CALL(expression_get_type, rhs, &right);
            if (left != DUCKDB_V2_EXPRESSION_TYPE_BOUND_COLUMN_REF ||
                right != DUCKDB_V2_EXPRESSION_TYPE_VALUE_CONSTANT) continue;
            idx_t index, column;
            CALL(expression_column_ref_get_index, lhs, &index);
            CALL(table_function_filter_pushdown_get_column_index, info, index, &column);
            Value value;
            CALL(expression_constant_get_value, rhs, &value.handle);
            bool is_null;
            CALL(value_is_null, value.handle, &is_null);
            if (is_null) continue;
            Type type;
            DUCKDB_V2_LOGICAL_TYPE_ID id;
            CALL(value_get_logical_type, value.handle, &type.handle);
            CALL(logical_type_get_id, type.handle, &id);
            if (id == DUCKDB_V2_LOGICAL_TYPE_ID_BIGINT) {
                int64_t number;
                CALL(value_get_bigint, value.handle, &number);
                predicates[column] = std::to_string(number);
            } else if (id == DUCKDB_V2_LOGICAL_TYPE_ID_VARCHAR) {
                Text text;
                CALL(value_get_varchar, value.handle, &text);
                predicates[column] = std::string(text.ptr, text.len);
            }
        }
    });
}

void init_scan(duckdb_v2_table_function_init_global_info_handle info, Context, Error *err) {
    run(err, [&](Failure &failure) {
        CALL(table_function_init_global_set_max_threads, info, 1);
        void *ptr;
        CALL(table_function_init_global_get_bind_data, info, &ptr);
        const auto &binding = *static_cast<Binding *>(ptr);
        std::vector<Predicate> filters;
        for (auto &[col, text] : binding.predicates) {
            filters.push_back({col, {text.data(), text.size()}});
        }
        Scan *scan;
        check_rest(rest_start(binding.plan, filters.data(), filters.size(), &scan));
        std::unique_ptr<Scan, decltype(&rest_scan_free)> owner(scan, rest_scan_free);
        duckdb_v2_opaque data{scan, [](void *p) { rest_scan_free(static_cast<Scan *>(p)); }, nullptr};
        CALL(table_function_init_global_set_global_state, info, &data);
        owner.release();
    });
}

void execute(duckdb_v2_table_function_exec_info_handle info, Context context, Error *err) {
    run(err, [&](Failure &failure) {
        duckdb_v2_factory_handle factory;
        CALL(context_get_factory, context, &factory);
        void *ptr;
        CALL(table_function_exec_get_global_state, info, &ptr);
        auto scan = static_cast<Scan *>(ptr);
        duckdb_v2_data_chunk_handle chunk;
        CALL(table_function_exec_get_output_chunk, info, &chunk);
        idx_t capacity, columns;
        CALL(data_chunk_get_capacity, chunk, &capacity);
        CALL(data_chunk_get_vector_count, chunk, &columns);
        size_t rows;
        check_rest(rest_next(scan, capacity, &rows));
        for (idx_t c = 0; c < columns; ++c) {
            duckdb_v2_vector_handle vector;
            CALL(data_chunk_get_vector, chunk, c, &vector);
            CALL(vector_set_size, vector, rows);
            for (size_t r = 0; r < rows; ++r) {
                Text cell = rest_cell(scan, r * columns + c);
                if (!cell.ptr) {
                    CALL(vector_set_null, vector, r);
                } else {
                    Value value;
                    CALL(value_create_varchar, factory, &cell, &value.handle);
                    CALL(vector_set_value, vector, r, value.handle);
                }
            }
        }
    });
}

struct Function {
    duckdb_v2_table_function_handle handle = nullptr;
    ~Function() { duckdb_v2_table_function_destroy(&handle); }
};
} // namespace

DUCKDB_EXTENSION_ENTRYPOINT(duckdb_v2_extension_handle extension, Context context, Error *err) {
    run(err, [&](Failure &failure) {
        duckdb_v2_factory_handle factory;
        CALL(context_get_factory, context, &factory);
        Function fn;
        CALL(table_function_create, factory, &fn.handle);
        Text name{"rest_scan", 9}, param{"table_name", 10}, varchar{"VARCHAR", 7};
        CALL(table_function_set_name, fn.handle, &name);
        duckdb_v2_function_signature_handle signature;
        CALL(table_function_get_signature, fn.handle, &signature);
        Type type;
        CALL(factory_create_type_from_text, factory, &varchar, &type.handle);
        CALL(function_signature_add_parameter, signature, &param, type.handle, nullptr,
             DUCKDB_V2_FUNCTION_PARAMETER_KIND_POSITIONAL_ONLY);
        CALL(table_function_set_bind_callback, fn.handle, bind_table);
        CALL(table_function_set_filter_pushdown_callback, fn.handle, pushdown);
        CALL(table_function_set_init_global_callback, fn.handle, init_scan);
        CALL(table_function_set_exec_callback, fn.handle, execute);
        CALL(extension_register_table_function, extension, fn.handle);
    });
}
