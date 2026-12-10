{{ config(
    materialized='incremental',
    pre_hook="{% if is_incremental() %}delete from {{ this }} where field = 'observed_holder_key'{% endif %}"
) }}

with candidates as (
    select * from {{ ref('icard_account') }}
    union all
    select * from {{ ref('account_edit_events') }}
)
select * from candidates
{% if is_incremental() %}
where not exists (select 1 from {{ this }} as saved where saved.event_id = candidates.event_id)
{% endif %}
