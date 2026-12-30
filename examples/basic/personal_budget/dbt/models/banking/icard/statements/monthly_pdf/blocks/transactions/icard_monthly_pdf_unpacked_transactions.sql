{{ config(materialized='view') }}

{{ icard_unpack_transactions(
    ref('icard_monthly_pdf_transaction_rows'),
    'credit - debit',
    'CASE WHEN credit <> 0 THEN credit_currency ELSE debit_currency END',
    ['ordered_via', 'exchange_rate']
) }}
