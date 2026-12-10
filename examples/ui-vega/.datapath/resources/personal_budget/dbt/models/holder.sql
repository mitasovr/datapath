{{ config(materialized='view') }}

{{ datapath_browse.wide('holder_current_fields',
    row_id='unique_key', field='field', version='version', value='value',
    order_by='event_id', column_order=['name', 'alias_for', 'uploaded_at']) }}
