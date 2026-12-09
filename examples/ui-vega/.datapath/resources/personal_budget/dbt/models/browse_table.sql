{{ config(materialized='view') }}

{# Keep the card and account branches first to stay within SQLite's catalog expansion limit. #}
{{ datapath_browse.browse('card', 'unique_key') }}
union all
{{ datapath_browse.browse('card_field_events', 'event_id', parent='card') }}
union all
{{ datapath_browse.browse('card_edits', 'uuid', parent='card_field_events') }}
union all
{{ datapath_browse.browse('account', 'unique_key') }}
union all
{{ datapath_browse.browse('account_field_events', 'event_id', parent='account') }}
union all
{{ datapath_browse.browse('account_edits', 'uuid', parent='account_field_events') }}
union all
{{ datapath_browse.browse('transactions', 'unique_key') }}
union all
{{ datapath_browse.browse('icard_uploaded_statements', 'uuid', parent='icard_transactions') }}
union all
{{ datapath_browse.browse('icard_upload_transaction_events', 'event_id', parent='icard_xls_transaction_field_events') }}
union all
{{ datapath_browse.browse('icard_xls_unpacked_transactions', ['upload_id', 'source_row'], parent='icard_uploaded_statements') }}
union all
{{ datapath_browse.browse('icard_xls_transaction_field_events', 'event_id', parent='icard_xls_unpacked_transactions') }}
union all
{{ datapath_browse.browse('icard_transactions', 'event_id', parent='transactions') }}
union all
{{ datapath_browse.browse('icard_monthly_pdf_jobs', 'unique_key', parent='icard_transactions') }}
union all
{{ datapath_browse.browse('icard_monthly_pdf_blocks', ['file_sha256', 'block'], parent='pdf_extraction_events') }}
union all
{{ datapath_browse.browse('pdf_extraction_events', 'unique_key', parent='icard_monthly_pdf_jobs') }}
union all
{{ datapath_browse.browse('icard_xls_holder', ['upload_id', 'source_row'], parent='icard_uploaded_statements') }}
union all
{{ datapath_browse.browse('icard_xls_account', ['upload_id', 'source_row'], parent='icard_uploaded_statements') }}
union all
{{ datapath_browse.browse('icard_monthly_pdf_holder', ['upload_id', 'source_row'], parent='icard_monthly_pdf_blocks') }}
union all
{{ datapath_browse.browse('icard_monthly_pdf_account', ['upload_id', 'source_row'], parent='icard_monthly_pdf_blocks') }}
union all
{{ datapath_browse.browse('holder', 'unique_key') }}
union all
{{ datapath_browse.browse('holder_field_events', 'event_id', parent='holder') }}
union all
{{ datapath_browse.browse('holder_edits', 'uuid', parent='holder_field_events') }}
union all
{{ datapath_browse.browse('icard_xls_holder_field_events', 'event_id', parent='holder_field_events') }}
union all
{{ datapath_browse.browse('icard_monthly_pdf_holder_field_events', 'event_id', parent='holder_field_events') }}
