{{ config(materialized='view') }}

select 'airbyte.sync' as event, uuid as unique_key,
       json_object('connection', 'front_page') as payload
from {{ ref('sync_requests') }}
where feed = 'front_page'
order by rowid
