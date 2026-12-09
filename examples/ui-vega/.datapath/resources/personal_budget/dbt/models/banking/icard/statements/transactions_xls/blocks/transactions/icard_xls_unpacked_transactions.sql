{{ config(materialized='view') }}

{{ icard_unpack_transactions(
    ref('icard_xls_transaction_rows'),
    'coalesce(credit, -debit)',
    'coalesce(credit_currency, debit_currency)',
    ['source_unique_key']
) }}
