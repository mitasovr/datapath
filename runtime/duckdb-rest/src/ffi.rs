//! DuckDB 2.0.1 loadable extension. Only this module deals in raw DuckDB handles.
#[allow(
    non_camel_case_types,
    non_upper_case_globals,
    non_snake_case,
    dead_code,
    clippy::all
)]
mod sys {
    include!(concat!(env!("OUT_DIR"), "/duckdb.rs"));
}
use super::{Kind, Op, Plan, Scan};
use anyhow::{anyhow, ensure, Context, Result};
use std::ffi::c_void;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::ptr::{null, null_mut};
use std::sync::OnceLock;
use sys::*;

type ErrorSlot = *mut duckdb_v2_error_info_handle;
static API: OnceLock<duckdb_ext_api_v2> = OnceLock::new();

fn api() -> &'static duckdb_ext_api_v2 {
    API.get().expect("initialized before registration")
}

fn text(s: &str) -> duckdb_v2_str {
    duckdb_v2_str {
        ptr: s.as_ptr().cast(),
        len: s.len() as idx_t,
    }
}

impl Default for duckdb_v2_str {
    fn default() -> Self {
        Self {
            ptr: null(),
            len: 0,
        }
    }
}

// Copy while the owner (value or error) is still alive. Strings can contain NUL.
unsafe fn copy_text(s: duckdb_v2_str) -> Result<String> {
    if s.len == 0 {
        return Ok(String::new());
    }
    ensure!(!s.ptr.is_null(), "missing DuckDB string");
    Ok(std::str::from_utf8(std::slice::from_raw_parts(s.ptr.cast(), s.len as usize))?.to_owned())
}

// Callers only use this for v2 functions ending in an optional, owned error slot.
// Callback error slots are borrowed and handled separately by boundary().
macro_rules! call {
    ($name:ident, $($arg:expr),+ $(,)?) => {{
        let mut detail = null_mut();
        let code = api().$name.context(stringify!($name))?($($arg,)+ &mut detail);
        if code != DUCKDB_V2_ERROR_NONE {
            return Err(api_error(detail, stringify!($name)));
        }
    }};
}

macro_rules! out {
    ($name:ident, $($arg:expr),+ $(,)?) => {{
        let mut result = Default::default();
        call!($name, $($arg,)+ &mut result);
        result
    }};
}

unsafe fn api_error(mut info: duckdb_v2_error_info_handle, operation: &str) -> anyhow::Error {
    let mut message = duckdb_v2_str::default();
    api().duckdb_v2_error_info_get_text.unwrap()(info, &mut message);
    let message = copy_text(message).unwrap_or_default();
    api().duckdb_v2_error_info_destroy.unwrap()(&mut info);
    anyhow!("{operation}: {message}")
}

unsafe fn boundary(slot: ErrorSlot, f: impl FnOnce() -> Result<()>) {
    let msg = match catch_unwind(AssertUnwindSafe(f)) {
        Ok(Ok(())) => return,
        Ok(Err(err)) => format!("{err:#}"),
        Err(_) => "REST extension panic".to_owned(),
    };
    api().duckdb_v2_error_info_set_code.unwrap()(*slot, DUCKDB_V2_ERROR_INPUT_INVALID);
    api().duckdb_v2_error_info_set_text.unwrap()(*slot, &text(&msg));
}

// Only caller-owned API handles are wrapped. Contexts, vectors, factories,
// expression nodes and signatures are borrowed for one callback.
macro_rules! owned {
    ($wrapper:ident,$ty:ty,$destroy:ident) => {
        struct $wrapper($ty);
        impl Drop for $wrapper {
            fn drop(&mut self) {
                unsafe {
                    api().$destroy.unwrap()(&mut self.0);
                }
            }
        }
    };
}
owned!(Value, duckdb_v2_value_handle, duckdb_v2_value_destroy);
owned!(
    Type,
    duckdb_v2_logical_type_handle,
    duckdb_v2_logical_type_destroy
);
owned!(
    Function,
    duckdb_v2_table_function_handle,
    duckdb_v2_table_function_destroy
);

owned!(
    Setting,
    duckdb_v2_custom_option_handle,
    duckdb_v2_custom_option_destroy
);

unsafe fn settings(context: duckdb_v2_context_handle) -> Result<super::RestConfig> {
    let config = out!(duckdb_v2_context_get_config, context);
    let mut scope = 0;
    let mut value = null_mut();
    call!(
        duckdb_v2_config_get_option_value,
        config,
        &text("datapath_rest"),
        &mut value,
        &mut scope
    );
    let value = Value(value);
    let raw = copy_text(out!(duckdb_v2_value_get_varchar, value.0))?;
    if !raw.is_empty() {
        return Ok(serde_json::from_str(&raw)?);
    }
    // CLI and dbt load the extension in a process scoped to one resource.
    if let Some(registry) = std::env::var_os("REST_MOUNTS") {
        return Ok(super::RestConfig {
            manifest: registry.into(),
            mounted: true,
            ..Default::default()
        });
    }
    Ok(super::RestConfig {
        mounted: false,
        approvals: Default::default(),
        manifest: std::env::var_os("REST_MANIFEST")
            .context("set REST_MANIFEST to a trusted YAML file")?
            .into(),
        secret: std::env::var_os("REST_SECRET_FILE").map(Into::into),
        version: std::env::var("REST_MANIFEST_SHA256").ok(),
        credential: std::env::var("REST_CREDENTIAL_SHA256").ok(),
    })
}

struct Binding {
    plan: Plan,
    predicates: Vec<(usize, Op, String)>,
}

// The setter takes ownership only on success. DuckDB invokes destroy once
// after the final use, possibly on a different worker thread.
fn install<T: Send + 'static>(
    value: T,
    set: impl FnOnce(&mut duckdb_v2_opaque) -> Result<()>,
) -> Result<()> {
    unsafe extern "C" fn destroy<T>(ptr: *mut c_void) {
        let _ = catch_unwind(AssertUnwindSafe(|| drop(Box::from_raw(ptr.cast::<T>()))));
    }
    let ptr = Box::into_raw(Box::new(value));
    let mut data = duckdb_v2_opaque {
        ptr: ptr.cast(),
        destroy: Some(destroy::<T>),
        equals: None,
    };
    if let Err(err) = set(&mut data) {
        unsafe { drop(Box::from_raw(ptr)) };
        return Err(err);
    }
    Ok(())
}

unsafe extern "C" fn bind(
    info: duckdb_v2_function_bind_info_handle,
    result: duckdb_v2_table_function_bind_info_handle,
    context: duckdb_v2_context_handle,
    err: ErrorSlot,
) {
    boundary(err, || {
        let factory = out!(duckdb_v2_context_get_factory, context);
        let arg = Value(out!(duckdb_v2_function_bind_get_arg_value, info, 0));
        let name = copy_text(out!(duckdb_v2_value_get_varchar, arg.0))?;
        let plan = Plan::load(&name, settings(context)?)?;
        for (name, column) in &plan.table.columns {
            let kind = match column.kind() {
                Kind::Bigint => "BIGINT",
                Kind::Varchar => "VARCHAR",
                Kind::Double => "DOUBLE",
                Kind::Boolean => "BOOLEAN",
            };
            let ty = Type(out!(
                duckdb_v2_factory_create_type_from_text,
                factory,
                &text(kind)
            ));
            call!(
                duckdb_v2_table_function_bind_add_result_column,
                result,
                &text(name),
                ty.0
            );
        }
        install(
            Binding {
                plan,
                predicates: Vec::new(),
            },
            |data| {
                call!(duckdb_v2_function_bind_set_bind_data, info, data);
                Ok(())
            },
        )
    })
}

unsafe extern "C" fn pushdown(
    info: duckdb_v2_table_function_filter_pushdown_info_handle,
    _: duckdb_v2_context_handle,
    err: ErrorSlot,
) {
    boundary(err, || {
        let ptr = out!(duckdb_v2_table_function_filter_pushdown_get_bind_data, info);
        // This is the optimizer's mutable bind phase, before scan initialization.
        let binding = &mut *ptr.cast::<Binding>();
        binding.predicates.clear();
        let count = out!(
            duckdb_v2_table_function_filter_pushdown_get_filter_count,
            info
        );
        // Never accept/remove a predicate. All hints must be rechecked by DuckDB.
        for i in 0..count {
            let expr = out!(duckdb_v2_table_function_filter_pushdown_get_filter, info, i);
            let op = match out!(duckdb_v2_expression_get_type, expr) {
                DUCKDB_V2_EXPRESSION_TYPE_COMPARE_EQUAL => Op::Eq,
                DUCKDB_V2_EXPRESSION_TYPE_COMPARE_GREATERTHAN => Op::Gt,
                DUCKDB_V2_EXPRESSION_TYPE_COMPARE_GREATERTHANOREQUALTO => Op::Gte,
                DUCKDB_V2_EXPRESSION_TYPE_COMPARE_LESSTHAN => Op::Lt,
                DUCKDB_V2_EXPRESSION_TYPE_COMPARE_LESSTHANOREQUALTO => Op::Lte,
                _ => continue,
            };
            let lhs = out!(duckdb_v2_expression_get_child, expr, 0);
            let rhs = out!(duckdb_v2_expression_get_child, expr, 1);
            if out!(duckdb_v2_expression_get_type, lhs)
                != DUCKDB_V2_EXPRESSION_TYPE_BOUND_COLUMN_REF
                || out!(duckdb_v2_expression_get_type, rhs)
                    != DUCKDB_V2_EXPRESSION_TYPE_VALUE_CONSTANT
            {
                continue;
            }
            let index = out!(duckdb_v2_expression_column_ref_get_index, lhs);
            let column = out!(
                duckdb_v2_table_function_filter_pushdown_get_column_index,
                info,
                index
            ) as usize;
            let value = Value(out!(duckdb_v2_expression_constant_get_value, rhs));
            if out!(duckdb_v2_value_is_null, value.0) {
                continue;
            }
            let ty = Type(out!(duckdb_v2_value_get_logical_type, value.0));
            let literal = match out!(duckdb_v2_logical_type_get_id, ty.0) {
                DUCKDB_V2_LOGICAL_TYPE_ID_BIGINT => {
                    out!(duckdb_v2_value_get_bigint, value.0).to_string()
                }
                DUCKDB_V2_LOGICAL_TYPE_ID_VARCHAR => {
                    copy_text(out!(duckdb_v2_value_get_varchar, value.0))?
                }
                _ => continue,
            };
            binding.predicates.push((column, op, literal));
        }
        binding.predicates.sort_by_key(|p| p.0);
        let mut seen = std::collections::HashSet::new();
        binding.predicates.retain(|p| seen.insert((p.0, p.1)));
        Ok(())
    })
}

unsafe extern "C" fn init_scan(
    info: duckdb_v2_table_function_init_global_info_handle,
    _: duckdb_v2_context_handle,
    err: ErrorSlot,
) {
    boundary(err, || {
        call!(
            duckdb_v2_table_function_init_global_set_max_threads,
            info,
            1
        );
        let ptr = out!(duckdb_v2_table_function_init_global_get_bind_data, info);
        let binding = &*ptr.cast::<Binding>();
        let scan = Scan::new(&binding.plan, &binding.predicates)?;
        install(scan, |data| {
            call!(
                duckdb_v2_table_function_init_global_set_global_state,
                info,
                data
            );
            Ok(())
        })
    })
}

unsafe extern "C" fn execute(
    info: duckdb_v2_table_function_exec_info_handle,
    context: duckdb_v2_context_handle,
    err: ErrorSlot,
) {
    boundary(err, || {
        let factory = out!(duckdb_v2_context_get_factory, context);
        let ptr = out!(duckdb_v2_table_function_exec_get_global_state, info);
        // init_scan limits this scan to one worker. Each scan owns a distinct Box.
        let scan = &mut *ptr.cast::<Scan>();
        let chunk = out!(duckdb_v2_table_function_exec_get_output_chunk, info);
        let capacity = out!(duckdb_v2_data_chunk_get_capacity, chunk);
        let columns = out!(duckdb_v2_data_chunk_get_vector_count, chunk);
        let rows = scan.next(capacity as usize)?;
        for c in 0..columns {
            let vector = out!(duckdb_v2_data_chunk_get_vector, chunk, c);
            call!(duckdb_v2_vector_set_size, vector, rows as idx_t);
            for r in 0..rows {
                match &scan.cells[r * columns as usize + c as usize] {
                    Some(cell) => {
                        let value =
                            Value(out!(duckdb_v2_value_create_varchar, factory, &text(cell)));
                        call!(duckdb_v2_vector_set_value, vector, r as idx_t, value.0);
                    }
                    None => call!(duckdb_v2_vector_set_null, vector, r as idx_t),
                }
            }
        }
        Ok(())
    })
}

// Mirrors DUCKDB_EXTENSION_ENTRYPOINT. The loader selects API family v2;
// the extension footer additionally pins the exact DuckDB engine version.
#[no_mangle]
unsafe extern "C" fn rest_init_c_api_v2(input: *mut duckdb_v2_extension_input) {
    let input = &*input;
    let Some(get_api) = input.get_api else { return };
    let table = get_api(input.extension, c"v2.0.0".as_ptr()).cast::<duckdb_ext_api_v2>();
    if table.is_null() {
        return;
    }
    API.get_or_init(|| *table);
    boundary(input.err, || {
        let factory = out!(duckdb_v2_context_get_factory, input.context);
        let function = Function(out!(duckdb_v2_table_function_create, factory));
        let f = function.0;
        call!(duckdb_v2_table_function_set_name, f, &text("rest_scan"));
        let signature = out!(duckdb_v2_table_function_get_signature, f);
        let ty = Type(out!(
            duckdb_v2_factory_create_type_from_text,
            factory,
            &text("VARCHAR")
        ));
        let setting = Setting(out!(duckdb_v2_custom_option_create, factory));
        call!(
            duckdb_v2_custom_option_set_name,
            setting.0,
            &text("datapath_rest")
        );
        call!(duckdb_v2_custom_option_set_type, setting.0, ty.0);
        let empty = Value(out!(duckdb_v2_value_create_varchar, factory, &text("")));
        call!(
            duckdb_v2_custom_option_set_default_value,
            setting.0,
            empty.0
        );
        call!(
            duckdb_v2_custom_option_set_supports_scope,
            setting.0,
            DUCKDB_V2_SETTING_SCOPE_GLOBAL,
            true
        );
        call!(
            duckdb_v2_custom_option_set_default_scope,
            setting.0,
            DUCKDB_V2_SETTING_SCOPE_GLOBAL
        );
        call!(
            duckdb_v2_extension_register_custom_option,
            input.extension,
            setting.0
        );
        call!(
            duckdb_v2_function_signature_add_parameter,
            signature,
            &text("table_name"),
            ty.0,
            null_mut(),
            DUCKDB_V2_FUNCTION_PARAMETER_KIND_POSITIONAL_ONLY
        );
        call!(duckdb_v2_table_function_set_bind_callback, f, Some(bind));
        call!(
            duckdb_v2_table_function_set_filter_pushdown_callback,
            f,
            Some(pushdown)
        );
        call!(
            duckdb_v2_table_function_set_init_global_callback,
            f,
            Some(init_scan)
        );
        call!(duckdb_v2_table_function_set_exec_callback, f, Some(execute));
        call!(
            duckdb_v2_extension_register_table_function,
            input.extension,
            f
        );
        Ok(())
    })
}
