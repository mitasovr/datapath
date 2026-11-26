{{ config(materialized='view') }}

{{ datapath_browse.wide('todo_list',
    row_id='task_uuid', field='field', version='created_at', value='value',
    row_id_fallback='uuid', order_by='uuid') }}
