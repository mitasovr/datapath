{{ config(materialized='view') }}

select blocks.file_sha256 as upload_id, record.key + 1 as source_row,
       record.value ->> '$."label"' as label, record.value -> '$."lines"' as lines
from {{ ref('icard_monthly_pdf_blocks') }} as blocks
cross join json_each(blocks.records) as record
where blocks.block = 'account'
