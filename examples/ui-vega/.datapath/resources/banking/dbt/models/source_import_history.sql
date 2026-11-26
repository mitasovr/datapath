{{ config(materialized='view') }}

SELECT
  imports.uuid,
  imports.source_instance_id,
  imports.created_at,
  (
    SELECT group_concat(filename, ', ')
    FROM (
      SELECT DISTINCT files.filename
      FROM json_each(imports.tables) AS rows
      JOIN {{ source('publication', 'transaction_import_files') }} AS files
        ON files.provider_id = imports.provider_id
       AND files.subject_id = imports.subject_id
       AND files.sha256 = json_extract(rows.value, '$._datapath.sourceFileSha256')
      ORDER BY files.filename
    )
  ) AS source_files,
  CASE WHEN accepted.import_id IS NULL THEN 'Unpublished' ELSE 'Published' END AS publication_status
FROM {{ ref('bank_statement_imports') }} AS imports
LEFT JOIN {{ source('publication', 'transaction_publication_inputs') }} AS accepted ON accepted.import_id = imports.uuid
WHERE imports.source_instance_id IS NOT NULL
