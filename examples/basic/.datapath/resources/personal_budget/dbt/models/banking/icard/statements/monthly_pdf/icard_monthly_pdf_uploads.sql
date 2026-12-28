{{ config(materialized='incremental') }}

{% if 'uploader' in var('datapath_attachments', []) %}
SELECT jobs.unique_key AS upload_id, uploads.created_at AS uploaded_at
FROM {{ ref('icard_monthly_pdf_jobs') }} AS jobs
JOIN uploader.uploaded_files AS uploads
  ON uploads.file ->> '$.meta.sha256' = jobs.unique_key
{% if is_incremental() %}
WHERE NOT EXISTS (SELECT 1 FROM {{ this }} AS saved WHERE saved.upload_id = jobs.unique_key)
{% endif %}
{% else %}
SELECT CAST(NULL AS TEXT) AS upload_id, CAST(NULL AS TEXT) AS uploaded_at
WHERE 0
{% endif %}
