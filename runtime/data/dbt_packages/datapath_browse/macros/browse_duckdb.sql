{# DuckDB fixes the type of each expression. Encode values before unpivoting
   so a mixed row cannot implicitly cast a BIGINT to a DOUBLE or a timestamp. #}
{% macro duckdb_cell_type(value, dtype) -%}
  case when {{ value }} is null then 'null'
    {% if dtype == 'BLOB' %}else 'blob'
    {% elif dtype in ['TINYINT','SMALLINT','INTEGER','BIGINT','HUGEINT','UTINYINT','USMALLINT','UINTEGER','UBIGINT','UHUGEINT','BIGNUM'] %}else 'integer'
    {% elif dtype in ['FLOAT','DOUBLE'] or dtype.startswith('DECIMAL(') %}else 'real'
    {% else %}else 'text'
    {% endif %}
  end
{%- endmacro %}

{% macro duckdb_cell_text(value, dtype) -%}
  {% if dtype == 'BLOB' %}hex({{ value }}){% else %}cast({{ value }} as varchar){% endif %}
{%- endmacro %}

{% macro duckdb_browse(relation, keys, qualify_schema, parent) %}
  {% if not execute %}{{ return('select 1 where false') }}{% endif %}
  {% set quote = datapath_browse.sqlite_identifier %}
  {% set literal = datapath_browse.sql_literal %}
  {% set physical = relation if qualify_schema else quote(relation.identifier) %}
  {% set name = literal(relation.identifier) %}
  {% set columns = run_query('select name, type from pragma_table_info(' ~ literal(physical | string) ~ ') order by cid') %}
  {% set types = dict(zip(columns.columns[0].values(), columns.columns[1].values())) %}
  {% if not types or not keys or keys | reject('in', types) | list %}
    {{ exceptions.raise_compiler_error('datapath_browse requires physical columns and a key for ' ~ relation.identifier) }}
  {% endif %}

  select 'table' as kind, {{ name }} as table_name,
         null::varchar as column_name, null::integer as column_ordinal, null::varchar as declared_type,
         null::varchar as row_key, null::bigint as row_ordinal,
         null::varchar as cell_type, null::varchar as cell_value,
         relation_type, sql as relation_sql,
         {# Without a projection hint (e.g. direct SQL), always return the full count.
            DuckDB otherwise executes the scalar subquery even for a names-only catalog. #}
         (select count(*) from {{ physical }}
          where coalesce(list_contains(getvariable({{ literal('datapath_columns_' ~ this.identifier) }})::varchar[], 'row_count'), true)
         ) as row_count,
         {{ literal(parent) }} as parent_table
  from (
    select 'table' as relation_type, database_name, schema_name, table_name as rel, sql from duckdb_tables()
    union all
    select 'view', database_name, schema_name, view_name, sql from duckdb_views()
  ) meta
  where database_name = {{ literal(relation.database) }} and schema_name = {{ literal(relation.schema) }}
    and rel = {{ name }}

  union all
  select 'column', {{ name }}, name, cid, type, null, null, null, null, null, null, null, null
  from pragma_table_info({{ literal(physical | string) }})

  union all
  select 'cell', {{ name }}, cells.col, cells.ordinal, null,
         src.key_json, src.pos, cells.tag, cells.txt, null, null, null, null
  from (
    select {% for col in types %}r.{{ quote(col) }} as v{{ loop.index0 }}, {% endfor %}
           json_array(
             {% for key in keys %}
               {% set value = 'r.' ~ quote(key) %}
               json_array({{ datapath_browse.duckdb_cell_type(value, types[key]) }},
                          {{ datapath_browse.duckdb_cell_text(value, types[key]) }}){{ ',' if not loop.last }}
             {% endfor %}
           )::varchar as key_json,
           row_number() over (order by
             {% for key in keys %}r.{{ quote(key) }} nulls first{{ ',' if not loop.last }}{% endfor %}
           ) as pos
    from {{ physical }} r
  ) src
  cross join lateral (values
    {% for col, dtype in types.items() %}
      {% set value = 'src.v' ~ loop.index0 %}
      ({{ literal(col) }}, {{ loop.index0 }},
       {{ datapath_browse.duckdb_cell_type(value, dtype) }},
       {{ datapath_browse.duckdb_cell_text(value, dtype) }}){{ ',' if not loop.last }}
    {% endfor %}
  ) cells(col, ordinal, tag, txt)
{% endmacro %}
