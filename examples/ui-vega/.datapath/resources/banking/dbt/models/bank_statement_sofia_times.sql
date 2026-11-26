{{ config(materialized='view') }}

-- Europe/Sofia follows the EU transition rule for statement dates from 2002.
WITH source_times AS (
  SELECT DISTINCT CASE
    WHEN json_extract(rows.value, '$._datapath.sourceTableId') = 'icard-mobile-monthly-pdf'
      THEN json_extract(rows.value, '$.date') || ' ' || json_extract(rows.value, '$.time')
    ELSE json_extract(rows.value, '$.occurredAt')
  END AS source_time
  FROM {{ ref('bank_statement_imports') }}
  JOIN json_each(bank_statement_imports.tables) AS rows
), parsed AS (
  SELECT source_time,
    substr(source_time, 7, 4) || '-' || substr(source_time, 4, 2) || '-' || substr(source_time, 1, 2) AS local_date,
    substr(source_time, 12, 5) AS local_clock,
    date(substr(source_time, 7, 4) || '-03-31', '-6 days', 'weekday 0') AS spring,
    date(substr(source_time, 7, 4) || '-10-31', '-6 days', 'weekday 0') AS autumn
  FROM source_times
  WHERE source_time GLOB '[0-9][0-9].[0-9][0-9].[0-9][0-9][0-9][0-9] [0-9][0-9]:[0-9][0-9]'
    AND substr(source_time, 7, 4) >= '2002'
), offsets AS (
  SELECT *,
    CASE
      WHEN local_date IN (spring, autumn) AND local_clock >= '03:00' AND local_clock < '04:00' THEN NULL
      WHEN (local_date > spring OR (local_date = spring AND local_clock >= '04:00'))
       AND (local_date < autumn OR (local_date = autumn AND local_clock < '03:00')) THEN '+03:00'
      ELSE '+02:00'
    END AS utc_offset
  FROM parsed
  WHERE date(local_date, '+0 days') = local_date
    AND substr(local_clock, 1, 2) <= '23'
    AND substr(local_clock, 4, 2) <= '59'
)
SELECT source_time, local_date || 'T' || local_clock || ':00' || utc_offset AS occurred_at
FROM offsets
