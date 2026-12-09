{{ config(materialized='view') }}

with transactions as (
    select 'icard_xls_card' as source, upload_id, uploaded_at, card_reference
    from {{ ref('icard_xls_unpacked_transactions') }}
    union all
    select 'icard_monthly_pdf_card', upload_id, uploaded_at, card_reference
    from {{ ref('icard_monthly_pdf_unpacked_transactions') }}
)
select distinct json_array(json_array('icard', transactions.card_reference),
                           transactions.source, transactions.upload_id) as observation_id,
       transactions.uploaded_at as created_at, 'icard' as bank,
       transactions.card_reference
from transactions
where transactions.card_reference is not null and transactions.uploaded_at is not null
