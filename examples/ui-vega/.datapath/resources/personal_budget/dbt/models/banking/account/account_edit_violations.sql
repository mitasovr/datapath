{{ config(materialized='view') }}

select edits.uuid, 'Unknown account key' as message
from {{ ref('account_edits') }} as edits
where not exists (
    select 1 from {{ ref('account') }} as account
    where account.unique_key = edits.unique_key
)
