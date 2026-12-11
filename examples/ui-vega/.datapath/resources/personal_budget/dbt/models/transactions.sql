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
select wide.unique_key, json_extract(wide.unique_key, '$[0]') as bank,
       json_extract(wide.unique_key, '$[1]') as unique_id
       {% for field in fields %}, wide.{{ field }}{% endfor %},
       coalesce(
           (select min(account.account_uid)
            from {{ ref('account') }} as account
            where account.bank = json_extract(wide.unique_key, '$[0]')
              and (account.iban = wide.iban or account.account_number = wide.account_number)
            having count(*) = 1),
           (select min(account.account_uid)
            from {{ ref('card') }} as card
            join {{ ref('account') }} as account
              on account.bank = card.bank
             and (account.iban = card.iban or account.account_number = card.account_number)
            where card.bank = json_extract(wide.unique_key, '$[0]')
              and card.card_reference = wide.card_reference
            having count(*) = 1)
       ) as account_uid
from wide
