{{ config(materialized='view') }}

SELECT DISTINCT 'file.ready' AS event,
       json_extract(file, '$.meta.sha256') AS unique_key,
       '{}' AS payload
FROM {{ ref('uploaded_files').identifier }}
