{{ config(materialized='table', pre_hook='drop view if exists icard_xls_transaction_field_events') }}

with enriched as (
    select tx.*, statement.file ->> '$.tables[0].rows[4][1]' as holder_name
    from {{ ref('icard_xls_unpacked_transactions') }} as tx
    left join {{ ref('icard_uploaded_statements') }} as statement on statement.uuid = tx.upload_id
)
{{ icard_transaction_field_events('enriched', 'icard_transactions_xls', ['source_unique_key', 'holder_name']) }}
