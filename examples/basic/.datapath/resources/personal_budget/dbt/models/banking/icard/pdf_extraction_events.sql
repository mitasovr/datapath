{{ config(materialized='view') }}

SELECT event, unique_key, payload
FROM {{ ref('icard_monthly_pdf_jobs').identifier }}
