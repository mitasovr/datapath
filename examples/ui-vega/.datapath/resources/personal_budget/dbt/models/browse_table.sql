{{ config(materialized='view') }}

{{ datapath_browse.browse('icard_uploaded_statements', 'uuid') }}
union all
{{ datapath_browse.browse('icard_upload_transaction_events', 'event_id') }}
union all
{{ datapath_browse.browse('icard_xls_unpacked_transactions', ['upload_id', 'source_row']) }}
union all
{{ datapath_browse.browse('icard_xls_transaction_field_events', 'event_id') }}
union all
{{ datapath_browse.browse('icard_transactions', 'event_id') }}
