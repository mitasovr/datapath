{{ config(materialized='view') }}

with observations as (
    select * from {{ ref('icard_xls_holder_field_events') }}
    union all
    select * from {{ ref('icard_monthly_pdf_holder_field_events') }}
), events as (
    select unique_key, unique_key_field, event_id, source, upload_id, source_row,
           field, value_json, cast(null as text) as override,
           uploaded_at as created_at, 0 as edit_order
    from observations
    where uploaded_at is not null
    union all
    select unique_key, json_array(unique_key, field), json_array('holder_edit', uuid),
           'holder_edit', null, null, field, json_quote(value),
           "override", created_at, rowid
    from {{ ref('holder_edits') }}
)
select unique_key, unique_key_field, event_id, source, upload_id, source_row,
       field, value_json, override, created_at,
       row_number() over (
           partition by unique_key_field order by edit_order, julianday(created_at), event_id
       ) as version
from events
