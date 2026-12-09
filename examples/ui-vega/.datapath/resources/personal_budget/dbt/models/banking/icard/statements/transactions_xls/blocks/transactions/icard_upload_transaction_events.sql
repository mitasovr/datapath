{{ config(materialized='incremental') }}

SELECT events.*
FROM {{ ref('icard_xls_transaction_field_events') }} AS events
JOIN {{ ref('icard_uploaded_statements') }} AS uploads ON uploads.uuid = events.upload_id
WHERE 1 = 1
{% if var('datapath_deploy', false) %}
  AND events.field = 'source_unique_key'
{% endif %}
{% if is_incremental() %}
  AND NOT EXISTS (SELECT 1 FROM {{ this }} AS saved WHERE saved.event_id = events.event_id)
{% endif %}
