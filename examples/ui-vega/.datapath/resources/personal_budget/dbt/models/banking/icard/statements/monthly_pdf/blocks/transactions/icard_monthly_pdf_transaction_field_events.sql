{{ config(materialized='view') }}

{{ icard_transaction_field_events(
    ref('icard_monthly_pdf_unpacked_transactions'),
    'icard_transactions_pdf',
    ['ordered_via', 'exchange_rate']
) }}
