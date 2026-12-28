{{ config(materialized='view') }}

{% set bank_journals = {'icard': ref('icard_transactions')} %}

with bank_events as (
    {% for bank, journal in bank_journals.items() %}
    {% if not loop.first %}union all{% endif %}
    select json_array('{{ bank }}', row_id) as unique_key,
           field, value_json, version, event_id, source
    from {{ journal }}
    where field <> 'unique_id'
    {% endfor %}
), keyed as (
    select *, json_array(unique_key, field) as unique_key_field
    from bank_events
)
select unique_key, unique_key_field, field, value_json,
       -- with_priority requires distinct versions even when uploads share a timestamp.
       row_number() over (
           partition by unique_key_field order by version, event_id, source
       ) as version,
       cast(null as text) as override
from keyed
