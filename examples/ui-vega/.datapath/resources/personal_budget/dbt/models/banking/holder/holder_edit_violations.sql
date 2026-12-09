{{ config(materialized='view') }}

with recursive imported_holders as materialized (
    select distinct unique_key
    from {{ ref('holder_field_events') }}
    where source <> 'holder_edit'
), aliases as materialized (
    select unique_key, value as target, json_extract(event_id, '$[1]') as uuid
    from {{ ref('holder_current_fields') }}
    where field = 'alias_for' and value is not null
), reachable(origin, target) as (
    select unique_key, target from aliases
    union
    select reachable.origin, aliases.target
    from reachable
    join aliases on aliases.unique_key = reachable.target
)
select edit.uuid, 'Unknown holder key' as message
from {{ ref('holder_edits') }} as edit
where not exists (select 1 from imported_holders where unique_key = edit.unique_key)
union all
select aliases.uuid, 'Unknown alias target' as message
from aliases
where not exists (select 1 from imported_holders where unique_key = aliases.target)
union all
select aliases.uuid, 'Holder alias would create a cycle' as message
from aliases
join reachable on reachable.origin = aliases.unique_key and reachable.target = reachable.origin
