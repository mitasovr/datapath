{{ config(materialized='view') }}

WITH uploads AS (
    SELECT uuid, count(*) OVER (PARTITION BY json_extract(file, '$.meta.sha256')) AS copies
    FROM {{ ref('uploaded_files').identifier }}
)
SELECT uuid, 'This file has already been uploaded' AS message
FROM uploads
WHERE copies > 1
