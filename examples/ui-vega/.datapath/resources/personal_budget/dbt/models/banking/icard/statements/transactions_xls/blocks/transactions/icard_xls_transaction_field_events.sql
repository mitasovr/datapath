{{ config(materialized='view') }}

{{ icard_transaction_field_events(
    ref('icard_xls_unpacked_transactions'),
    'icard_transactions_xls',
    ['source_unique_key']
) }}
