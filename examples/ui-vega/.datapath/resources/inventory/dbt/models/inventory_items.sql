{{ config(materialized='view') }}

SELECT json_extract(payload_json, '$.sku') AS sku,
       json_extract(payload_json, '$.label') AS label,
       json_extract(payload_json, '$.quantity') AS quantity
FROM {{ source('publication', 'published_contract_rows') }}
WHERE contract_id = 'inventory' AND contract_version = 'v1'
