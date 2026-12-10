{{ config(materialized='view') }}

select * from {{ ref('icard_xls_account') }}
union all
select * from {{ ref('icard_monthly_pdf_account') }}
