{{ config(materialized='incremental') }}

SELECT events.*
FROM {{ ref('icard_xls_transaction_field_events') }} AS events
JOIN {{ ref('icard_uploaded_statements') }} AS uploads ON uploads.uuid = events.upload_id
WHERE {{ '0' if var('datapath_deploy', false) else '1' }}
{% if is_incremental() %}
  AND NOT EXISTS (SELECT 1 FROM {{ this }} AS saved WHERE saved.event_id = events.event_id)
{% endif %}
