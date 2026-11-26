{{ config(materialized='view') }}

SELECT i.uuid AS id, 'inventory/v1' AS contract,
       json_extract(j.value, '$.sku') AS sku,
       json_extract(j.value, '$.label') AS label,
       CAST(json_extract(j.value, '$.quantity') AS INTEGER) AS quantity,
       json_object(
         'source_file_sha256', json_extract(j.value, '$._datapath.sourceFileSha256'),
         'source_table_id', json_extract(j.value, '$._datapath.sourceTableId'),
         'source_row_index', json_extract(j.value, '$._datapath.physicalRowIndex')
       ) AS provenance
FROM {{ ref('inventory_imports') }} AS i, json_each(i.items) AS j
