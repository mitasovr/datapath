{% macro duckdb_table_shape(catalog, schema, identifier) %}
  {% set literal = datapath_browse.sql_literal %}
  {% set query %}
    select column_name, data_type, is_nullable, column_default
    from information_schema.columns
    where table_catalog = {{ literal(catalog) }} and table_schema = {{ literal(schema) }}
      and table_name = {{ literal(identifier) }}
    union all
    select null, constraint_type, null, constraint_text
    from duckdb_constraints()
    where database_name = {{ literal(catalog) }} and schema_name = {{ literal(schema) }}
      and table_name = {{ literal(identifier) }}
    order by 1, 2, 4
  {% endset %}
  {{ return(run_query(query).rows | map('list') | list) }}
{% endmacro %}

{% materialization datapath_table, adapter='duckdb' %}
  {% set target = this.incorporate(type='table') %}
  {% set existing = adapter.get_relation(database=this.database, schema=this.schema, identifier=this.identifier) %}
  {% if existing is none %}
    {% if config.get('sequence') %}
      {% call statement('sequence') %}
        create sequence if not exists {{ adapter.quote(config.get('sequence')) }}
      {% endcall %}
    {% endif %}
    {% call statement('main') %}
      create table {{ target }} ({{ sql }})
    {% endcall %}
  {% else %}
    {% if existing.type != 'table' %}
      {{ exceptions.raise_compiler_error(target ~ ' must be a persistent table') }}
    {% endif %}
    {% call statement('expected') %}
      create temp table datapath_expected_shape ({{ sql }})
    {% endcall %}
    {% set expected = datapath_browse.duckdb_table_shape('temp', 'main', 'datapath_expected_shape') %}
    {% set actual = datapath_browse.duckdb_table_shape(this.database, this.schema, this.identifier) %}
    {% if not expected or actual != expected %}
      {{ exceptions.raise_compiler_error(target ~ ' column mismatch. Expected: ' ~ expected ~ '; actual: ' ~ actual) }}
    {% endif %}
    {% call statement('main') %}
      drop table temp.datapath_expected_shape
    {% endcall %}
  {% endif %}
  {% do adapter.commit() %}
  {{ return({'relations': [target]}) }}
{% endmaterialization %}
