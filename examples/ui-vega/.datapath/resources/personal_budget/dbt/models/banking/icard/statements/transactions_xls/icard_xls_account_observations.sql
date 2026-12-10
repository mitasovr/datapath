{{ config(materialized='view') }}

with raw_fields as (
    select 'icard_xls_account' as source, raw.upload_id, statement.created_at, raw.label,
           case when typeof(raw.value) = 'real' and raw.value = cast(raw.value as integer)
                then cast(cast(raw.value as integer) as text)
                else cast(raw.value as text) end as value
    from {{ ref('icard_xls_account_rows') }} as raw
    join {{ ref('icard_uploaded_statements') }} as statement on statement.uuid = raw.upload_id
), raw_holders as (
    select 'icard_xls_account' as source,
           json_extract(observation_id, '$[1]') as upload_id, name
    from {{ ref('icard_xls_holder_observations') }}
)
select * from (
    {{ icard_account_observations() }}
)
