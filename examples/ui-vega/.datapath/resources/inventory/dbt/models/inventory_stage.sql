{{ config(materialized='view') }}

WITH file_uploads AS (
  SELECT file.value
  FROM {{ ref('inventory_imports') }} AS i,
       json_each(
         CASE json_type(i.items)
           WHEN 'object' THEN json_array(json(i.items))
           ELSE i.items
         END
       ) AS file
)
SELECT json_extract(row.value, '$[0]') AS sku,
       json_extract(row.value, '$[1]') AS label,
       CAST(json_extract(row.value, '$[2]') AS INTEGER) AS quantity
FROM file_uploads AS file,
     json_each(file.value, '$.tables') AS sheet,
     json_each(sheet.value, '$.rows') AS row
WHERE json_type(sheet.value, '$.columns') = 'array' OR row.key > 0

UNION ALL

SELECT json_extract(value, '$.sku') AS sku,
       json_extract(value, '$.label') AS label,
       CAST(json_extract(value, '$.quantity') AS INTEGER) AS quantity
FROM file_uploads
WHERE json_type(value, '$.sku') = 'text'
