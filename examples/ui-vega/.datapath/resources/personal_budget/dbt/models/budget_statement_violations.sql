{{ config(materialized='view') }}

WITH operations AS (
    SELECT import.uuid,
           entry.key + 1 AS sheet_row,
           entry.value ->> '$[0]' AS booked_at,
           entry.value ->> '$[4]' AS debit,
           entry.value ->> '$[5]' AS debit_currency,
           entry.value ->> '$[6]' AS credit,
           entry.value ->> '$[7]' AS credit_currency
    FROM {{ ref('budget_statement_imports') }} AS import,
         json_each(import.file, '$.tables[0].rows') AS entry
    WHERE entry.key >= 10
), dates AS (
    SELECT *,
           substr(booked_at, 7, 4) || '-' || substr(booked_at, 4, 2) ||
               '-' || substr(booked_at, 1, 2) AS iso_date
    FROM operations
), checked AS (
    SELECT uuid, sheet_row,
           CASE
               WHEN date(iso_date, '+0 days') IS NOT iso_date
                   OR substr(booked_at, 12, 2) > '23'
                   OR substr(booked_at, 15, 2) > '59'
                   THEN 'Invalid transaction date or time'
               WHEN (debit IS NULL) = (credit IS NULL)
                   THEN 'Expected exactly one debit or credit'
               WHEN (debit IS NULL) <> (debit_currency IS NULL)
                   OR (credit IS NULL) <> (credit_currency IS NULL)
                   THEN 'Amount and currency must be present together'
           END AS problem
    FROM dates
)
SELECT uuid, 'Row ' || sheet_row || ': ' || problem AS message
FROM checked
WHERE problem IS NOT NULL
