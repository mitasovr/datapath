{{ config(materialized='incremental') }}

{% if var('event', '') == 'pdf.extract' %}
    {% set result = var('extraction_result') %}
    {% set file_key = var('unique_key') | replace("'", "''") %}
    SELECT '{{ file_key }}' AS file_sha256, block.key AS block, block.value AS records
    FROM json_each('{{ tojson(result) | replace("'", "''") }}') AS block
    {% if is_incremental() %}
    WHERE NOT EXISTS (
        SELECT 1 FROM {{ this }} AS saved
        WHERE saved.file_sha256 = '{{ file_key }}' AND saved.block = block.key
    )
    {% endif %}
{% else %}
    SELECT CAST(NULL AS TEXT) AS file_sha256, CAST(NULL AS TEXT) AS block,
           CAST(NULL AS TEXT) AS records
    WHERE 0
{% endif %}
