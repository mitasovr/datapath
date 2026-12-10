{{ config(materialized='table', pre_hook='drop view if exists icard_monthly_pdf_transaction_field_events') }}

with header_fields as (
    select blocks.file_sha256 as upload_id, blocks.block,
           record.value ->> '$.label' as label,
           (select group_concat(value, ' ')
            from (select value from json_each(record.value, '$.lines') order by key)) as value
    from {{ ref('icard_monthly_pdf_blocks') }} as blocks
    cross join json_each(blocks.records) as record
    where blocks.block in ('holder', 'account')
), headers as (
    select upload_id,
           max(value) filter (where block = 'holder' and label = 'Name:') as holder_name,
           max(value) filter (where block = 'account' and label = 'IBAN:') as iban,
           max(value) filter (where block = 'account' and label = 'Account number:') as account_number
    from header_fields
    group by upload_id
), enriched as (
    select tx.*, headers.holder_name, headers.iban, headers.account_number
    from {{ ref('icard_monthly_pdf_unpacked_transactions') }} as tx
    left join headers using (upload_id)
)
{{ icard_transaction_field_events('enriched', 'icard_transactions_pdf', ['ordered_via', 'exchange_rate', 'holder_name', 'iban', 'account_number']) }}
