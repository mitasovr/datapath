{{ config(
    materialized='incremental',
    full_refresh=false,
    post_hook=[
        'create unique index if not exists account_identity_key on account_identities(unique_key)',
        'create unique index if not exists account_identity_uid on account_identities(account_uid)'
    ]
) }}

with keys as (
    select distinct unique_key
    from {{ ref('account_field_events') }}
    where source <> 'account_edit'
)
select keys.unique_key, lower(hex(randomblob(16))) as account_uid
from keys
{% if is_incremental() %}
where not exists (
    select 1 from {{ this }} as saved where saved.unique_key = keys.unique_key
)
{% endif %}
