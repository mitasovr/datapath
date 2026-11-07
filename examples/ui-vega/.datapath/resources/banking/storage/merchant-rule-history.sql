SELECT coalesce(nullif(rule_id, ''), uuid) AS uuid, uuid AS revision,
  created_at, 'like' AS match_type,
  CASE WHEN match_type IN ('exact', 'prefix')
    THEN replace(replace(replace(pattern, '\', '\\'), '%', '\%'), '_', '\_')
      || CASE WHEN match_type = 'prefix' THEN '%' ELSE '' END
    ELSE pattern END AS pattern,
  merchant, provider_id, '' AS subject_id, '0' AS priority,
  enabled, rowid AS event_order,
  count(*) OVER (PARTITION BY coalesce(nullif(rule_id, ''), uuid)) AS version_count
FROM merchant_rule_events
