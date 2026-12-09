{{ config(materialized='view') }}

with history as (
    {{ datapath_browse.with_priority('holder_field_events',
        row_id='unique_key', field='field', version='version', override='override') }}
)
select unique_key, field, version, event_id, json_extract(value_json, '$') as value
from history
where is_current = 1
