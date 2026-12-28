{{ config(materialized='view') }}

with raw_fields as (
    select 'icard_monthly_pdf_account' as source, raw.upload_id, upload.uploaded_at as created_at, raw.label,
           (select group_concat(value, ' ')
            from (select value from json_each(raw.lines) order by key)) as value
    from {{ ref('icard_monthly_pdf_account_rows') }} as raw
    join {{ ref('icard_monthly_pdf_uploads') }} as upload using (upload_id)
), raw_holders as (
    select 'icard_monthly_pdf_account' as source,
           json_extract(observation_id, '$[1]') as upload_id, name
    from {{ ref('icard_monthly_pdf_holder_observations') }}
)
select * from (
    {{ icard_account_observations() }}
)
