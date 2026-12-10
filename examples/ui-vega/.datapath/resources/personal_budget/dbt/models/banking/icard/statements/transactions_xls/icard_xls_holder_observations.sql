{{ config(materialized='view') }}

with observations as (
    select raw.upload_id, raw.source_row, statement.created_at as uploaded_at, raw.value as name
    from {{ ref('icard_xls_holder_rows') }} as raw
    join {{ ref('icard_uploaded_statements') }} as statement on statement.uuid = raw.upload_id
    where raw.source_row = 5
)
select * from (
    {{ holder_observations() }}
)
