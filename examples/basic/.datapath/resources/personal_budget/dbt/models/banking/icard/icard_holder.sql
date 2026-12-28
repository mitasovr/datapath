{{ config(materialized='view') }}

select * from {{ ref('icard_xls_holder') }}
union all
select * from {{ ref('icard_monthly_pdf_holder') }}
