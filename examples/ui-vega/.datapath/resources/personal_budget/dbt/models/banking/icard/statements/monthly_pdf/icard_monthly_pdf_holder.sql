{{ config(materialized='table', pre_hook='drop view if exists icard_monthly_pdf_holder_field_events') }}

with journal as (
    {{ datapath_browse.to_journal('icard_monthly_pdf_holder_observations', 'observation_id', 'version',
        ['name', 'alias_for', 'uploaded_at']) }}
), events as (
    select json_extract(row_id, '$[0]') as unique_key,
           json_extract(row_id, '$[1]') as upload_id,
           json_extract(row_id, '$[2]') as source_row,
           version as uploaded_at, field, value_json
    from journal
)
select unique_key, json_array(unique_key, field) as unique_key_field,
       json_array('icard_monthly_pdf_holder', upload_id, source_row, field) as event_id,
       'icard_monthly_pdf_holder' as source, upload_id, source_row, uploaded_at, field, value_json
from events
