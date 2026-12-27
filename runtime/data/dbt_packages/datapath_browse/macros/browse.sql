{% macro sql_literal(value) -%}
  '{{ value | replace("'", "''") }}'
{%- endmacro %}

{% macro sqlite_identifier(name) -%}
  "{{ name | replace('"', '""') }}"
{%- endmacro %}

{% macro cell_text(value) -%}
  case typeof({{ value }})
    when 'blob' then hex({{ value }})
    when 'real' then case
      when {{ value }} > 1.7976931348623157e308 then 'Infinity'
      when {{ value }} < -1.7976931348623157e308 then '-Infinity'
      else printf('%!.26g', {{ value }}) end
    else cast({{ value }} as text)
  end
{%- endmacro %}

{% macro row_key(key, source_alias) -%}
  json_array(
  {%- for column in key %}
    {% set value = source_alias ~ '.' ~ datapath_browse.sqlite_identifier(column) %}
    json_array(typeof({{ value }}), {{ datapath_browse.cell_text(value) }})
    {%- if not loop.last %}, {% endif %}
  {%- endfor %}
  )
{%- endmacro %}

{% macro browse(model, key, qualify_schema=true, parent='') %}
  {% set relation = ref(model) if model is string else model %}
  {% set keys = [key] if key is string else key %}
  {% if target.type == 'duckdb' %}
    {{ return(datapath_browse.duckdb_browse(relation, keys, qualify_schema, parent)) }}
  {% endif %}
  select cast(null as text) as kind,
         cast(null as text) as table_name,
         cast(null as text) as column_name,
         cast(null as integer) as column_ordinal,
         cast(null as text) as declared_type,
         cast(null as text) as row_key,
         cast(null as integer) as row_ordinal,
         cast(null as text) as cell_type,
         cast(null as text) as cell_value,
         cast(null as text) as relation_type,
         cast(null as text) as relation_sql,
         cast(null as integer) as row_count,
         cast(null as text) as parent_table
   where 0
  {% set relation_id = datapath_browse.sql_literal(relation.identifier) %}
  {% set prefix = 'main.' if qualify_schema else '' %}
  {% set physical = prefix ~ datapath_browse.sqlite_identifier(relation.identifier) %}
  {% set columns = [] %}
  {% if execute %}
    {% set schema = run_query('select name from pragma_table_xinfo(' ~ relation_id ~ ') where hidden <> 1 order by cid') %}
    {% set columns = schema.columns[0].values() %}
    {% if not columns or not keys or not (keys | reject('in', columns) | list | length == 0) %}
      {{ exceptions.raise_compiler_error('datapath_browse requires physical columns and a key for ' ~ relation.identifier) }}
    {% endif %}
  {% endif %}

  union all
  select 'table', {{ relation_id }}, null, null, null, null, null, null, null,
         type, sql, (select count(*) from {{ physical }}), {{ datapath_browse.sql_literal(parent) }}
    from {{ prefix }}sqlite_schema
   where name = {{ relation_id }} and type in ('table', 'view')

  union all
  select 'column', {{ relation_id }}, name, cid, type, null, null, null, null, null, null, null, null
    from pragma_table_xinfo({{ relation_id }})
   where hidden <> 1

  {% if columns %}
  union all
  select 'cell', {{ relation_id }}, column_name, column_ordinal, null,
         row_key, row_ordinal, typeof(cell), {{ datapath_browse.cell_text('cell') }}, null, null, null, null
    from (
      select columns.name as column_name, columns.cid as column_ordinal,
             physical_rows.row_key, physical_rows.row_ordinal,
             case columns.name
               {% for column in columns %}
               when {{ datapath_browse.sql_literal(column) }} then physical_rows.value_{{ loop.index0 }}
               {% endfor %}
             end as cell
        from (
          select {{ datapath_browse.row_key(keys, 'r') }} as row_key,
                 row_number() over (order by
                   {% for column in keys %}r.{{ datapath_browse.sqlite_identifier(column) }}, {% endfor %}
                   {{ datapath_browse.row_key(keys, 'r') }} collate binary
                 ) as row_ordinal,
                 {% for column in columns %}
                 r.{{ datapath_browse.sqlite_identifier(column) }} as value_{{ loop.index0 }}{% if not loop.last %}, {% endif %}
                 {% endfor %}
            from {{ physical }} r
        ) physical_rows
        cross join pragma_table_xinfo({{ relation_id }}) columns
       where columns.hidden <> 1
    )
  {% endif %}
{% endmacro %}
