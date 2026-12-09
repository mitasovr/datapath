{{ config(materialized='view') }}

select unique_key, json_array(unique_key, field) as unique_key_field,
       json_array('account_edit', uuid) as event_id, 'account_edit' as source,
       cast(null as text) as upload_id, created_at, field,
       json_quote(value) as value_json, "override", printf('%020d', rowid) as version
from {{ ref('account_edits') }}
