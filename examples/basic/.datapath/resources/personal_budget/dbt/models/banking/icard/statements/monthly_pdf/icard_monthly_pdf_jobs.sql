{{ config(materialized='incremental', tags=['upload']) }}

{% if var('event', '') == 'file.ready' and var('source_resource', '') == 'uploader'
      and 'uploader' in var('datapath_attachments', []) %}
    {% set blocks = var('pdf_formats')['banking/icard/statements/monthly_pdf'] %}
    WITH candidate AS (
        SELECT json_extract(file, '$.meta.sha256') AS unique_key,
               json_extract(file, '$.layout') AS layout
        FROM uploader.uploaded_files
        WHERE json_extract(file, '$.meta.sha256') = '{{ var("unique_key") | replace("'", "''") }}'
          AND json_type(file, '$.layout') = 'object'
    ), markers AS (
        SELECT candidate.unique_key, lower(trim(observation.value ->> '$.text')) AS text
        FROM candidate, json_each(candidate.layout, '$.observations') AS observation
        WHERE observation.value ->> '$.page' = 1
    ), matching AS (
        SELECT unique_key
        FROM markers
        GROUP BY unique_key
        HAVING count(DISTINCT text) FILTER (
            WHERE text IN ('statement', 'account holder', 'account details', 'iban:',
                           'opening balance', 'closing balance', 'ordered via', 'exch. rate', 'debit', 'credit')
        ) = 10
        AND count(*) FILTER (WHERE instr(text, 'icard: icard ad') > 0) > 0
    )
    SELECT 'pdf.extract' AS event, candidate.unique_key,
           json_object('layout', json(candidate.layout),
                       'formats', json('{{ tojson(blocks) | replace("'", "''") }}'),
                       'select', 'icard_monthly_pdf_blocks+') AS payload
    FROM candidate JOIN matching USING (unique_key)
    {% if is_incremental() %}
    WHERE NOT EXISTS (SELECT 1 FROM {{ this }} AS saved WHERE saved.unique_key = candidate.unique_key)
    {% endif %}
{% else %}
    SELECT CAST(NULL AS TEXT) AS event, CAST(NULL AS TEXT) AS unique_key,
           CAST(NULL AS TEXT) AS payload
    WHERE 0
{% endif %}
