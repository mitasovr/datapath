{{ config(materialized='view') }}

SELECT
  uuid,
  name,
  provider_id,
  subject_id,
  created_at
FROM {{ ref('bank_source_instances') }}
