{{ config(materialized='view') }}

with observations as (
    select raw.upload_id, raw.source_row, upload.uploaded_at,
           (select group_concat(value, ' ')
            from (select value from json_each(raw.lines) order by key)) as name
    from {{ ref('icard_monthly_pdf_holder_rows') }} as raw
    join {{ ref('icard_monthly_pdf_uploads') }} as upload using (upload_id)
    where raw.label = 'Name:'
)
select * from (
    {{ holder_observations() }}
)
