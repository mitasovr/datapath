{{ config(materialized='view') }}

{% set fields = ['bank', 'card_reference', 'iban', 'account_number'] %}

with wide as (
    {{ datapath_browse.wide('card_current_fields',
        row_id='unique_key', field='field', version='version', value='value',
        order_by='event_id', column_order=fields) }}
)
select wide.unique_key
       {% for field in fields %}, wide.{{ field }}{% endfor %},
       (select min(account.account_uid)
        from {{ ref('account') }} as account
        where account.bank = wide.bank
          and (account.iban = wide.iban or account.account_number = wide.account_number)
        having count(*) = 1) as account_uid
from wide
