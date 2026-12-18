{{ config(materialized='view') }}

select 'airbyte.sync' as event, uuid as unique_key,
       json_object('connection', 'local_codex') as payload
from {{ ref('sync_requests') }}
where feed = 'sessions'
order by rowid
