{{ config(materialized='view') }}

{% set fields = [
    'transaction_date', 'amount', 'currency', 'occurrence', 'transaction_type',
    'description', 'details', 'card_reference', 'merchant', 'description_amount',
    'description_currency', 'source_unique_key', 'ordered_via', 'exchange_rate', 'holder_name', 'iban', 'account_number'
] %}

with wide as (
    {{ datapath_browse.wide('transaction_current_fields',
        row_id='unique_key', field='field', version='version', value='value',
        order_by='unique_key_field', column_order=fields) }}
)
select unique_key, json_extract(unique_key, '$[0]') as bank,
       json_extract(unique_key, '$[1]') as unique_id
       {% for field in fields %}, {{ field }}{% endfor %}
from wide
