{#
  Version must be non-null and unique within each (row_id, field) pair.
  Override values are 'set', 'release', and ordinary events (null or '').
  The input must leave effective_version and is_current available for output.
#}
{% macro with_priority(model, row_id, field, version, override) %}
  {% set relation = ref(model) if model is string else model %}
  {% set quote = datapath_browse.sqlite_identifier %}
  {% set physical = relation if target.type == 'duckdb' else quote(relation.schema) ~ '.' ~ quote(relation.identifier) %}
  {% set collation = '' if target.type == 'duckdb' else ' collate binary' %}
  {% set equal = 'is not distinct from' if target.type == 'duckdb' else 'is' %}
  {% set row_col = 'src.' ~ quote(row_id) ~ collation %}
  {% set field_col = 'src.' ~ quote(field) ~ collation %}
  {% set version_col = 'src.' ~ quote(version) %}
  {% set override_col = 'src.' ~ quote(override) ~ collation %}
  with event_versions as (
    select {{ row_col }} as entity,
           {{ field_col }} as attribute,
           max({{ version_col }}) filter (where {{ override_col }} = 'set') as last_set,
           max({{ version_col }}) filter (where {{ override_col }} = 'release') as last_release,
           max({{ version_col }}) filter (
             where {{ override_col }} is null or {{ override_col }} = ''
           ) as last_ordinary
      from {{ physical }} as src
     group by {{ row_col }}, {{ field_col }}
  ),
  current_versions as (
    select entity, attribute,
           case
             when last_set is not null and (last_release is null or last_set > last_release)
             then last_set
           end as active_set,
           last_ordinary
      from event_versions
  )
  select src.*,
         case
           when current_versions.active_set = {{ version_col }} then {{ version_col }}
           when current_versions.active_set is null
                and ({{ override_col }} is null or {{ override_col }} = '') then {{ version_col }}
         end as effective_version,
         case
           when {{ version_col }} = coalesce(current_versions.active_set, current_versions.last_ordinary)
           then 1
           else 0
         end as is_current
    from {{ physical }} as src
    join current_versions
      on {{ row_col }} {{ equal }} current_versions.entity
     and {{ field_col }} {{ equal }} current_versions.attribute
{% endmacro %}
