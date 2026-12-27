{% macro to_journal(model, row_id, version, fields=none) %}
  {% set relation = ref(model) if model is string else model %}
  {% set quote = datapath_browse.sqlite_identifier %}
  {% set literal = datapath_browse.sql_literal %}
  {# SQLite only folds ASCII letters when matching identifiers. #}
  {% set ascii_fold = ''.maketrans('ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz') %}
  {% set keys = [row_id.translate(ascii_fold), version.translate(ascii_fold)] %}
  {% set selected = [] %}
  {% if execute %}
    {% if target.type == 'duckdb' %}
      {% set schema = run_query('select name, lower(name) from pragma_table_info(' ~ literal(relation | string) ~ ') order by cid') %}
    {% else %}
      {% set schema = run_query(
        'select name, lower(name) from pragma_table_xinfo(' ~ literal(relation.identifier) ~ ', ' ~ literal(relation.schema) ~
        ') where hidden <> 1 order by cid'
      ) %}
    {% endif %}
    {% set columns = schema.columns[0].values() %}
    {% set column_keys = schema.columns[1].values() %}
    {% if keys[0] not in column_keys or keys[1] not in column_keys %}
      {{ exceptions.raise_compiler_error('to_journal: row_id and version must name columns in ' ~ relation.identifier) }}
    {% endif %}
    {% if fields is none %}
      {% for column, key in schema.rows if key not in keys %}
        {% do selected.append(column) %}
      {% endfor %}
    {% else %}
      {% if fields is string or fields is mapping or fields is not sequence %}
        {{ exceptions.raise_compiler_error('to_journal: fields must be a sequence of column names') }}
      {% endif %}
      {% set seen = keys | list %}
      {% for field in fields %}
        {% set key = field.translate(ascii_fold) if field is string else none %}
        {% if field is not string or key not in column_keys or key in seen %}
          {{ exceptions.raise_compiler_error('to_journal: unknown, duplicate or key field: ' ~ field) }}
        {% endif %}
        {% do selected.append(columns[column_keys.index(key)]) %}
        {% do seen.append(key) %}
      {% endfor %}
    {% endif %}
  {% endif %}

  {% if selected and target.type == 'duckdb' %}
    {# Encode before unpivoting so DuckDB cannot coerce heterogeneous cells to one type. #}
    select src.{{ quote(row_id) }} as row_id, cells.field, src.{{ quote(version) }} as version,
           cells.value_json, null::varchar as override
      from {{ relation }} as src
      cross join lateral (values
        {% for field in selected %}
          {% set cell = 'src.' ~ quote(field) %}
          ({{ literal(field) }}, case
             when typeof({{ cell }}) = 'BLOB' or cast(to_json({{ cell }}) as varchar) in ('NaN','Infinity','-Infinity')
             then error('Unsupported journal value')
             else coalesce(cast(to_json({{ cell }}) as varchar), 'null') end){{ ',' if not loop.last }}
        {% endfor %}
      ) as cells(field, value_json)
  {% elif selected %}
    {# Drop the JSON subtype of text expressions and retain enough digits for binary64 round trips. #}
    {# json_quote rejects BLOBs. Force a JSON error for infinities on all supported SQLite versions. #}
    select row_id, field, version,
           case typeof(cell)
             when 'text' then json_quote(cell || '')
             when 'real' then case
               when cell > 1.7976931348623157e308 or cell < -1.7976931348623157e308
                 then json('Non-finite real cannot be stored as a journal value')
               else printf('%!.26g', cell)
             end
             else json_quote(cell)
           end as value_json,
           null as override
      from (
        select src.{{ quote(row_id) }} as row_id,
               fields.value as field,
               src.{{ quote(version) }} as version,
               case fields.key
                 {% for field in selected %}
                 when {{ loop.index0 }} then src.{{ quote(field) }}
                 {% endfor %}
               end as cell
          from {{ quote(relation.schema) }}.{{ quote(relation.identifier) }} as src
          cross join json_each({{ literal(tojson(selected)) }}) as fields
      ) as journal_cells
  {% else %}
    select null as row_id, null as field, null as version,
           null as value_json, null as override
     where 0
  {% endif %}
{% endmacro %}
