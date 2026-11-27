{% materialization datapath_table, adapter='sqlite' %}
  {% set target = this.incorporate(type='table') %}
  {% set existing = adapter.get_relation(database=this.database, schema=this.schema, identifier=this.identifier) %}
  {% if existing is none %}
    {% call statement('main') %}
      create table {{ target }} ({{ sql }})
    {% endcall %}
  {% else %}
    {% if existing.type != 'table' %}
      {{ exceptions.raise_compiler_error(target ~ ' must be a persistent table') }}
    {% endif %}
    {# Materialize the declared shape in temp so SQLite supplies the canonical column metadata. #}
    {% call statement('expected') %}
      create temp table datapath_expected_shape ({{ sql }})
    {% endcall %}
    {% set columns = 'name, upper(type) as declared_type, "notnull", dflt_value, pk, hidden' %}
    {% set expected = run_query("select " ~ columns ~ " from pragma_table_xinfo('datapath_expected_shape','temp') order by name") %}
    {% set actual = run_query("select " ~ columns ~ " from pragma_table_xinfo(" ~ datapath_browse.sql_literal(this.identifier) ~ ",'main') order by name") %}
    {% if actual.rows | map('list') | list != expected.rows | map('list') | list %}
      {{ exceptions.raise_compiler_error(target ~ ' column mismatch. Expected: ' ~ expected.rows | map('list') | list ~ '; actual: ' ~ actual.rows | map('list') | list) }}
    {% endif %}
    {% call statement('main') %}
      drop table temp.datapath_expected_shape
    {% endcall %}
  {% endif %}
  {% do adapter.commit() %}
  {{ return({'relations': [target]}) }}
{% endmaterialization %}
