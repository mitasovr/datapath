{{ config(materialized='view') }}

WITH operations AS (
  SELECT t.*, s.account_hint, s.details,
    CASE
      WHEN t.description GLOB '[*][0-9][0-9][0-9][0-9],*' THEN substr(t.description, 2, 4)
      WHEN substr(s.card_hint, -4) GLOB '[0-9][0-9][0-9][0-9]' THEN substr(s.card_hint, -4)
      ELSE ''
    END AS card,
    trim(substr(s.details, instr(s.details, ',') + 1)) AS detail_tail
  FROM {{ ref('transactions_analytics_context') }} t
  JOIN {{ ref('transactions_stable') }} s USING (provider_id, subject_id, unique_key)
  WHERE t.analytics_flow IS NOT NULL
    AND t.provider_id NOT IN ('acceptance-bank-a', 'acceptance-bank-b')
    AND t.currency IS NOT NULL
), transfer_source AS (
  SELECT *,
    trim(substr(detail_tail, 1, instr(detail_tail, ',') - 1)) AS source,
    trim(substr(detail_tail, instr(detail_tail, ',') + 1)) AS target_tail
  FROM operations
  WHERE provider_id = 'icard' AND transaction_type = 'Balance transfer'
), transfers AS (
  SELECT *, trim(substr(target_tail, 1, instr(target_tail, ',') - 1)) AS target
  FROM transfer_source
), paired AS (
  SELECT provider_id, subject_id, occurred_at, analytics_day, currency, source, target,
    abs(value) AS amount,
    count(CASE WHEN value < 0 THEN 1 END) AS debits,
    count(CASE WHEN value > 0 THEN 1 END) AS credits
  FROM transfers
  GROUP BY provider_id, subject_id, occurred_at, analytics_day, currency, source, target, abs(value)
), profile_matches AS (
  SELECT debit.provider_id, debit.subject_id, debit.analytics_day, debit.currency,
    debit.subject_id AS source, credit.subject_id AS target, -debit.value AS amount,
    count(*) OVER (PARTITION BY debit.provider_id, debit.subject_id, debit.unique_key) AS debit_matches,
    count(*) OVER (PARTITION BY credit.provider_id, credit.subject_id, credit.unique_key) AS credit_matches
  FROM operations debit JOIN operations credit
    ON debit.provider_id = credit.provider_id AND debit.subject_id <> credit.subject_id
    AND debit.occurred_at = credit.occurred_at AND debit.currency = credit.currency
    AND debit.value = -credit.value
  WHERE debit.provider_id = 'icard' AND debit.value < 0
    AND debit.transaction_type = 'Internal Transfer' AND debit.source_unique_key LIKE 'MTIPS%'
    AND credit.transaction_type = 'Internal Transfer' AND credit.source_unique_key LIKE 'MTIPR%'
), purchases AS (
  SELECT * FROM operations
  WHERE value < 0 AND analytics_flow = 'Расходы'
    AND (transaction_type IN ('POS Payment', 'Card payment')
      OR (transaction_type = 'Online payment'
        AND (card <> '' OR (provider_id = 'icard' AND source_unique_key LIKE 'CACNP%'))))
), categories AS (
  SELECT p.provider_id, p.subject_id, p.unique_key, p.analytics_day, p.currency,
    p.card, p.account_hint, p.value, coalesce(nullif(trim(g.value), ''), 'Без категории') AS category
  FROM purchases p LEFT JOIN json_each(p.analytics_categories) g
  GROUP BY p.provider_id, p.subject_id, p.unique_key, category
), allocations AS (
  SELECT *, count(*) OVER (PARTITION BY provider_id, subject_id, unique_key) AS category_count
  FROM categories
)
SELECT 'account_transfer' AS kind, provider_id, subject_id, analytics_day AS day, currency,
  source, target, amount, NULL AS account_hint
FROM paired
WHERE debits = 1 AND credits = 1 AND source <> '' AND target <> '' AND source <> target
UNION ALL
SELECT 'unresolved_transfer', t.provider_id, t.subject_id, t.analytics_day, t.currency,
  coalesce(t.source, ''), coalesce(t.target, ''), abs(t.value), NULL
FROM transfers t
WHERE NOT EXISTS (
  SELECT 1 FROM paired p
  WHERE p.provider_id = t.provider_id AND p.subject_id = t.subject_id
    AND p.occurred_at = t.occurred_at AND p.analytics_day = t.analytics_day
    AND p.currency = t.currency AND p.source = t.source AND p.target = t.target AND p.amount = abs(t.value)
    AND p.debits = 1 AND p.credits = 1 AND p.source <> '' AND p.target <> '' AND p.source <> p.target
)
UNION ALL
SELECT 'profile_transfer_candidate', provider_id, subject_id, analytics_day, currency,
  source, target, amount, NULL
FROM profile_matches WHERE debit_matches = 1 AND credit_matches = 1
UNION ALL
SELECT 'card_spend', provider_id, subject_id, analytics_day, currency,
  card, category, -value / CAST(category_count AS REAL), account_hint
FROM allocations
UNION ALL
SELECT 'salary', provider_id, subject_id, analytics_day, currency,
  'Зарплата', 'EUR Salary', value, NULL
FROM operations
WHERE provider_id = 'icard' AND subject_id = 'roman' AND currency = 'EUR'
  AND value > 0 AND transaction_type = 'Received bank transfer'
  AND source_unique_key LIKE 'MTBTR%' AND upper(details) LIKE '%ZAPLATA%'
