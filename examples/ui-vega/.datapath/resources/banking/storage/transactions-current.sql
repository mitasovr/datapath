WITH seed_descriptors AS (
  SELECT t.*,
    CASE WHEN instr(t.merchant, '*') > 1 AND substr(t.merchant, instr(t.merchant, '*') - 1, 1) = ' '
      THEN ltrim(substr(t.merchant, instr(t.merchant, '*') + 1)) ELSE trim(t.merchant) END AS descriptor,
    CASE WHEN instr(t.merchant, '*') > 1 AND substr(t.merchant, instr(t.merchant, '*') - 1, 1) = ' '
      THEN 1 ELSE 0 END AS processor_prefix
  FROM transactions_stable t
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
), matches AS (
  SELECT t.provider_id, t.subject_id, t.unique_key, r.uuid, r.merchant,
    row_number() OVER (
      PARTITION BY t.provider_id, t.subject_id, t.unique_key
      ORDER BY r.created_at DESC, r.event_order DESC, r.uuid DESC
    ) AS match_rank
  FROM transactions_stable t
  JOIN merchant_rules_current r ON r.enabled = '1'
    AND (r.provider_id = '' OR r.provider_id = t.provider_id)
    AND t.merchant LIKE r.pattern ESCAPE '\'
)
SELECT t.occurred_at, t.value, t.currency, t.description,
  coalesce(w.merchant, t.merchant) AS merchant,
  t.merchant AS merchant_original,
  t.provider_id, t.subject_id, t.unique_key, t.source_unique_key, t.transaction_type,
  files.source_files,
  r.uuid AS merchant_rule_id,
  CASE WHEN w.uuid IS NOT NULL THEN 'matched' ELSE 'unmatched' END AS merchant_rule_status,
  coalesce(r.pattern, CASE WHEN length(t.suggested_name) > 0
    THEN '%' || replace(replace(replace(t.suggested_name, '\', '\\'), '%', '\%'), '_', '\_') || '%'
    ELSE '' END) AS merchant_rule_pattern,
  coalesce(r.merchant, t.suggested_name, '') AS merchant_rule_replacement,
  'like' AS merchant_rule_match_type,
  '0' AS merchant_rule_priority,
  coalesce(r.provider_id, t.provider_id) AS merchant_rule_provider_id,
  '' AS merchant_rule_subject_id
FROM suggestions t
LEFT JOIN matches w ON w.provider_id = t.provider_id AND w.subject_id = t.subject_id
  AND w.unique_key = t.unique_key AND w.match_rank = 1
LEFT JOIN merchant_rules_current r ON r.uuid = w.uuid
LEFT JOIN transaction_file_labels files ON files.provider_id = t.provider_id
  AND files.subject_id = t.subject_id AND files.unique_key = t.unique_key
