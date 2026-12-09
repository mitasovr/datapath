{{ config(
    materialized='incremental',
    pre_hook="{% if is_incremental() %}delete from {{ this }} where field = 'observed_holder_key'{% endif %}"
) }}

with journal as (
    {{ datapath_browse.to_journal('icard_account_observations', 'observation_id', 'created_at',
        ['bank', 'name', 'account_number', 'iban', 'currency', 'holder_name']) }}
), events as (
    select json_extract(row_id, '$[0]') as unique_key,
           json_extract(row_id, '$[1]') as source,
           json_extract(row_id, '$[2]') as upload_id,
           version as created_at, field, value_json, override
    from journal
    where value_json <> 'null'
), candidates as (
    select unique_key, json_array(unique_key, field) as unique_key_field,
           event_id, source, upload_id, created_at, field, value_json, override,
           coalesce(strftime('%Y-%m-%dT%H:%M:%fZ', created_at), created_at) || '|' || event_id as version
    from (
        select events.*, json_array(source, upload_id, unique_key, field) as event_id
        from events
    )
    union all
    select * from {{ ref('account_edit_events') }}
)
select * from candidates
{% if is_incremental() %}
where not exists (select 1 from {{ this }} as saved where saved.event_id = candidates.event_id)
{% endif %}
