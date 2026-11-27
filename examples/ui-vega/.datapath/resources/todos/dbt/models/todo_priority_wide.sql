{{ config(materialized='view') }}

{{ datapath_browse.wide('todo_eligible_fields', row_id='row_id', field='field',
    version='effective_version', value='value_json', order_by='effective_version',
    column_order=['title', 'done', 'deleted']) }}
