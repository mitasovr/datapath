WITH versions AS (
  SELECT *, rowid AS event_order, coalesce(nullif(rule_id, ''), uuid) AS rule_key,
    row_number() OVER (
      PARTITION BY coalesce(nullif(rule_id, ''), uuid)
      ORDER BY created_at DESC, rowid DESC
    ) AS version_rank,
    count(*) OVER (PARTITION BY coalesce(nullif(rule_id, ''), uuid)) AS version_count
  FROM merchant_rule_events
)
SELECT rule_key AS uuid, uuid AS revision, created_at, 'like' AS match_type,
  CASE WHEN match_type IN ('exact', 'prefix')
    THEN replace(replace(replace(pattern, '\', '\\'), '%', '\%'), '_', '\_')
      || CASE WHEN match_type = 'prefix' THEN '%' ELSE '' END
    ELSE pattern END AS pattern,
  merchant, provider_id, '' AS subject_id, '0' AS priority, enabled, version_count, event_order
FROM versions WHERE version_rank = 1
