{{ config(materialized='view') }}

SELECT DISTINCT sku, label, quantity
FROM {{ ref('inventory_stage') }}
