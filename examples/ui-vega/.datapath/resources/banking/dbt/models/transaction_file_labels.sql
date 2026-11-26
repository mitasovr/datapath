{{ config(materialized='view') }}

SELECT provider_id, subject_id, unique_key, group_concat(label, ', ') AS source_files
FROM (
  SELECT DISTINCT s.provider_id, s.subject_id, s.unique_key,
    coalesce(f.filename, s.format_id) AS label
  FROM {{ source('publication', 'transaction_publication_sources') }} s
  LEFT JOIN {{ source('publication', 'transaction_import_files') }} f
    ON f.provider_id = s.provider_id AND f.subject_id = s.subject_id AND f.sha256 = s.sha256
  ORDER BY label
)
GROUP BY provider_id, subject_id, unique_key
