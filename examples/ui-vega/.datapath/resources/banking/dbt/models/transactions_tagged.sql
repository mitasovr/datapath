{{ config(materialized='view') }}

WITH seed_descriptors AS (
  SELECT t.*,
    CASE WHEN instr(t.merchant, '*') > 1 AND substr(t.merchant, instr(t.merchant, '*') - 1, 1) = ' '
      THEN ltrim(substr(t.merchant, instr(t.merchant, '*') + 1)) ELSE trim(t.merchant) END AS descriptor,
    CASE WHEN instr(t.merchant, '*') > 1 AND substr(t.merchant, instr(t.merchant, '*') - 1, 1) = ' '
      THEN 1 ELSE 0 END AS processor_prefix
  FROM {{ ref('transactions_stable') }} t
), seed_names AS (
  SELECT *, trim(CASE
    WHEN processor_prefix = 1 THEN substr(descriptor, 1, instr(descriptor || ' ', ' ') - 1)
    WHEN instr(descriptor, '*') > 0 THEN substr(descriptor, 1, instr(descriptor, '*') - 1)
    WHEN descriptor GLOB '*[0-9]*' THEN substr(descriptor, 1, instr(descriptor || ' ', ' ') - 1)
    WHEN instr(descriptor, '  ') > 0 THEN substr(descriptor, 1, instr(descriptor, '  ') - 1)
    ELSE descriptor END) AS seed
  FROM seed_descriptors
), suggestions AS (
  SELECT *, CASE WHEN instr(seed, '-') > 0
      AND length(substr(seed, instr(seed, '-') + 1)) > 0
      AND substr(seed, instr(seed, '-') + 1) NOT GLOB '*[^0-9]*'
    THEN substr(seed, 1, instr(seed, '-') - 1) ELSE seed END AS suggested_name
  FROM seed_names
)
SELECT t.occurred_at, t.value, t.currency, t.description,
  CASE WHEN a.merchant_status = 'conflict' THEN NULL ELSE coalesce(tag.name, t.merchant) END AS merchant,
  t.merchant AS merchant_original,
  t.provider_id, t.subject_id, t.unique_key, t.source_unique_key, t.transaction_type, files.source_files,
  CASE WHEN a.merchant_status = 'matched'
    THEN json_extract(a.merchant_matches, '$[0].rule_id') END AS merchant_rule_id,
  a.merchant_status AS merchant_rule_status,
  CASE WHEN length(t.suggested_name) > 0
    THEN '%' || replace(replace(replace(t.suggested_name, '\', '\\'), '%', '\%'), '_', '\_') || '%'
    ELSE '' END AS merchant_rule_pattern,
  coalesce(t.suggested_name, '') AS merchant_rule_replacement,
  'like' AS merchant_rule_match_type, '0' AS merchant_rule_priority,
  t.provider_id AS merchant_rule_provider_id, '' AS merchant_rule_subject_id,
  a.rule_matches, a.group_tag_ids,
  (SELECT group_concat(name, ', ') FROM (
    SELECT assigned.name, assigned.tag_id IS NOT a.merchant_tag_id AS non_merchant
    FROM {{ ref('tags_current') }} assigned
    WHERE assigned.tag_id = a.merchant_tag_id
      OR assigned.tag_id IN (SELECT value FROM json_each(a.group_tag_ids))
    ORDER BY non_merchant, assigned.name COLLATE NOCASE, assigned.tag_id
  )) AS tag_labels
FROM suggestions t
JOIN {{ ref('transaction_tag_assignments') }} a USING (provider_id, subject_id, unique_key)
LEFT JOIN {{ ref('tags_current') }} tag ON tag.tag_id = a.merchant_tag_id
LEFT JOIN {{ ref('transaction_file_labels') }} files ON files.provider_id = t.provider_id
  AND files.subject_id = t.subject_id AND files.unique_key = t.unique_key
