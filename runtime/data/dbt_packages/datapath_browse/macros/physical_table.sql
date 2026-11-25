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

{% macro physical_table(tables) %}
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
         cast(null as integer) as row_count
   where 0
  {% for name, spec in tables.items() %}
    {% set relation = source(*spec.source) if spec.get('source') else ref(spec.model) %}
    {% set relation_id = datapath_browse.sql_literal(relation.identifier) %}
    {% set table_name = datapath_browse.sql_literal(name) %}
    {% set physical = 'main.' ~ datapath_browse.sqlite_identifier(relation.identifier) %}
    {% set columns = [] %}
    {% if execute %}
      {% set schema = run_query('select name from pragma_table_xinfo(' ~ relation_id ~ ') where hidden <> 1 order by cid') %}
      {% set columns = schema.columns[0].values() %}
      {% if not columns or not spec.key or not (spec.key | reject('in', columns) | list | length == 0) %}
        {{ exceptions.raise_compiler_error('datapath_browse requires physical columns and a key for ' ~ name) }}
      {% endif %}
    {% endif %}

    union all
    select 'table', {{ table_name }}, null, null, null, null, null, null, null,
           type, sql, (select count(*) from {{ physical }})
      from main.sqlite_schema
     where name = {{ relation_id }} and type in ('table', 'view')

    union all
    select 'column', {{ table_name }}, name, cid, type, null, null, null, null, null, null, null
      from pragma_table_xinfo({{ relation_id }})
     where hidden <> 1

    {% if columns %}
    union all
    select 'cell', {{ table_name }}, column_name, column_ordinal, null,
           row_key, row_ordinal, typeof(cell), {{ datapath_browse.cell_text('cell') }}, null, null, null
      from (
        select columns.name as column_name, columns.cid as column_ordinal,
               physical_rows.row_key, physical_rows.row_ordinal,
               case columns.name
                 {% for column in columns %}
                 when {{ datapath_browse.sql_literal(column) }} then physical_rows.value_{{ loop.index0 }}
                 {% endfor %}
               end as cell
          from (
            select {{ datapath_browse.row_key(spec.key, 'r') }} as row_key,
                   row_number() over (order by
                     {% for column in spec.key %}r.{{ datapath_browse.sqlite_identifier(column) }}, {% endfor %}
                     {{ datapath_browse.row_key(spec.key, 'r') }} collate binary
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
  {% endfor %}
{% endmacro %}
