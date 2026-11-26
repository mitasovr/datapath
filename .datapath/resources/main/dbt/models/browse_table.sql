{{ config(materialized='view') }}

{{ datapath_browse.browse('task_events', 'uuid') }}
union all
{{ datapath_browse.browse('task_browser_snapshot', 'uuid') }}
union all
{{ datapath_browse.browse('task_timeline', 'event_uuid') }}
