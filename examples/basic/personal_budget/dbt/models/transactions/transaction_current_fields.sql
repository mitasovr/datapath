{{ config(materialized='view') }}

with history as (
    {{ datapath_browse.with_priority('transaction_field_events',
        row_id='unique_key', field='field', version='version', override='override') }}
)
select unique_key, unique_key_field, field, version, json_extract(value_json, '$') as value
from history
where is_current = 1
