{{ config(materialized='view') }}

{{ datapath_browse.with_priority('todo_field_events', row_id='row_id', field='field',
    version='version', override='override') }}
