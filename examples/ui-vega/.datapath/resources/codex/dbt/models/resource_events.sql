{{ config(materialized='view') }}

select 'airbyte.sync' as event, uuid as unique_key, json_object('connection','codex') as payload
from {{ ref('sync_requests') }} where feed = 'sync'
