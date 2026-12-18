{{ config(materialized='view') }}

-- Preserve the identity of every existing single-feed request.
select 'airbyte.sync' as event, unique_key, json_object('connection', connection) as payload
from (
    select rowid as seq, uuid as unique_key, 'local_codex' as connection
    from {{ ref('sync_requests') }} where feed in ('sessions', 'all')
    union all
    select rowid, case when feed = 'all' then uuid || ':limits' else uuid end, 'codex_limits'
    from {{ ref('sync_requests') }} where feed in ('limits', 'all')
)
order by seq, unique_key
