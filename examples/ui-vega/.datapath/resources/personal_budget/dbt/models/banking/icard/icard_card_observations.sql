{{ config(materialized='view') }}

with transactions as (
    select 'icard_xls_card' as source, upload_id, uploaded_at, card_reference
    from {{ ref('icard_xls_unpacked_transactions') }}
    union all
    select 'icard_monthly_pdf_card', upload_id, uploaded_at, card_reference
    from {{ ref('icard_monthly_pdf_unpacked_transactions') }}
), pdf_accounts as (
    select json_extract(observation_id, '$[2]') as upload_id, iban, account_number
    from {{ ref('icard_monthly_pdf_account_observations') }}
)
select distinct json_array(json_array('icard', transactions.card_reference),
                           transactions.source, transactions.upload_id) as observation_id,
       transactions.uploaded_at as created_at, 'icard' as bank,
       transactions.card_reference, pdf_accounts.iban, pdf_accounts.account_number
from transactions
left join pdf_accounts on pdf_accounts.upload_id = transactions.upload_id
                      and transactions.source = 'icard_monthly_pdf_card'
where transactions.card_reference is not null and transactions.uploaded_at is not null
