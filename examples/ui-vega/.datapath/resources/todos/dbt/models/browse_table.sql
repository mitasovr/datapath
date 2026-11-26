{{ config(materialized='view') }}

{{ datapath_browse.browse('todo_list', 'uuid') }}
union all
{{ datapath_browse.browse('todo_list_state', 'uuid') }}
union all
{{ datapath_browse.browse('todo_list_wide', 'task_uuid') }}
