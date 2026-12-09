{{ config(materialized='view') }}

{{ datapath_browse.browse('transactions', 'unique_key') }}
union all
{{ datapath_browse.browse('icard_uploaded_statements', 'uuid') }}
union all
{{ datapath_browse.browse('icard_upload_transaction_events', 'event_id') }}
union all
{{ datapath_browse.browse('icard_xls_unpacked_transactions', ['upload_id', 'source_row']) }}
union all
{{ datapath_browse.browse('icard_xls_transaction_field_events', 'event_id') }}
union all
{{ datapath_browse.browse('icard_transactions', 'event_id') }}
union all
{{ datapath_browse.browse('icard_monthly_pdf_jobs', 'unique_key') }}
union all
{{ datapath_browse.browse('icard_monthly_pdf_blocks', ['file_sha256', 'block']) }}
union all
{{ datapath_browse.browse('pdf_extraction_events', 'unique_key') }}
