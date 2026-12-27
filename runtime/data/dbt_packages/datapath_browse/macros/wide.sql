{% macro wide(model, row_id, field, version, value, order_by=none, row_id_fallback=none, column_order=[]) %}
  {% set relation = ref(model) if model is string else model %}
  {% set quote = datapath_browse.sqlite_identifier %}
  {% set literal = datapath_browse.sql_literal %}
  {% set duckdb = target.type == 'duckdb' %}
  {% set field_col = 'src.' ~ quote(field) ~ ('' if duckdb else ' collate binary') %}
  {% set order_col = 'src.' ~ quote(order_by or ('rowid' if duckdb else '_rowid_')) %}
  {% set names = column_order | list %}
  {% if execute %}
    {% if order_by is none %}
      {% if duckdb %}
        {% set physical = adapter.get_relation(database=relation.database, schema=relation.schema, identifier=relation.identifier) %}
        {% set table = physical is not none and physical.type == 'table' %}
      {% else %}
        {% set kind = run_query('select type from main.sqlite_schema where name = ' ~ literal(relation.identifier)) %}
        {% set table = kind.rows | length == 1 and kind.rows[0][0] == 'table' %}
      {% endif %}
      {% if not table %}
        {{ exceptions.raise_compiler_error('wide: supply an order_by column for ' ~ relation.identifier) }}
      {% endif %}
    {% endif %}
    {% set discover %}
      select typeof({{ field_col }}), 'field:' || {{ field_col }}
      from {{ relation }} as src
      group by {{ field_col }}
      order by min({{ order_col }}), {{ field_col }}
    {% endset %}
    {% for kind, label in run_query(discover).rows %}
      {% if label is none or kind != ('VARCHAR' if duckdb else 'text') %}
        {{ exceptions.raise_compiler_error('wide: field names must be text in ' ~ relation.identifier) }}
      {% endif %}
      {% if label[6:] not in names %}{% do names.append(label[6:]) %}{% endif %}
    {% endfor %}
    {% set used = [row_id | lower] %}
    {% for name in names %}
      {% if not name or name | lower in used %}
        {{ exceptions.raise_compiler_error('wide: empty or conflicting output column: ' ~ name) }}
      {% endif %}
      {% do used.append(name | lower) %}
    {% endfor %}
  {% endif %}
  {% set row_expr = 'src.' ~ quote(row_id) %}
  {% if row_id_fallback %}
    {% set row_expr = 'coalesce(' ~ row_expr ~ ', src.' ~ quote(row_id_fallback) ~ ')' %}
  {% endif %}
  with ranked as (
    select {{ row_expr }} as entity, {{ field_col }} as attribute, src.{{ quote(value) }} as cell,
           row_number() over (
             partition by {{ row_expr }}, {{ field_col }}
             order by src.{{ quote(version) }} desc, {{ order_col }} desc
           ) as position
    from {{ relation }} as src
  )
  select entity as {{ quote(row_id) }}
  {% for name in names %}
       , max(case when attribute = {{ literal(name) }} then cell end) as {{ quote(name) }}
  {% endfor %}
    from ranked
   where position = 1
   group by entity
{% endmacro %}
