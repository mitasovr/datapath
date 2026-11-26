{{ config(materialized='view') }}

WITH RECURSIVE matches AS (
  SELECT t.provider_id, t.subject_id, t.unique_key,
    tag.tag_id, tag.name, tag.tag_kind, rule.rule_id, rule.pattern, rule.provider_id AS rule_provider_id, rule.uuid AS revision, rule.match_field
  FROM {{ ref('transactions_stable') }} t
  JOIN {{ ref('tag_rules_current') }} rule ON (rule.provider_id = '' OR rule.provider_id = t.provider_id)
    AND ((rule.match_field = 'merchant' AND t.merchant LIKE rule.pattern ESCAPE '\')
      OR (rule.match_field = 'transaction_type' AND t.transaction_type = rule.pattern))
  JOIN {{ ref('tags_current') }} tag ON tag.tag_id = rule.tag_id
), rule_details AS (
  SELECT provider_id, subject_id, unique_key,
    json_group_array(json_object('tag_id', tag_id, 'name', name, 'tag_kind', tag_kind,
      'rule_id', rule_id, 'pattern', pattern, 'provider_id', rule_provider_id, 'revision', revision)) AS rule_matches
  FROM (SELECT * FROM matches WHERE match_field = 'merchant' ORDER BY provider_id, subject_id, unique_key, tag_kind, tag_id, rule_id)
  GROUP BY provider_id, subject_id, unique_key
), merchants AS (
  SELECT provider_id, subject_id, unique_key, count(DISTINCT tag_id) AS candidate_count,
    CASE WHEN count(DISTINCT tag_id) = 1 THEN min(tag_id) END AS merchant_tag_id,
    json_group_array(json_object('tag_id', tag_id, 'name', name, 'rule_id', rule_id, 'pattern', pattern))
      AS merchant_matches
  FROM (
    SELECT * FROM matches WHERE tag_kind = 'merchant'
    ORDER BY provider_id, subject_id, unique_key, tag_id, rule_id
  )
  GROUP BY provider_id, subject_id, unique_key
), reachable(provider_id, subject_id, unique_key, tag_id) AS (
  SELECT provider_id, subject_id, unique_key, tag_id FROM matches WHERE tag_kind = 'group'
  UNION
  SELECT provider_id, subject_id, unique_key, merchant_tag_id FROM merchants WHERE candidate_count = 1
  UNION
  SELECT r.provider_id, r.subject_id, r.unique_key, link.parent_tag_id
  FROM reachable r JOIN {{ ref('tag_links_current') }} link ON link.child_tag_id = r.tag_id
), categorized AS (
  SELECT r.* FROM reachable r
  JOIN {{ ref('tags_current') }} tag ON tag.tag_id = r.tag_id AND tag.tag_kind = 'group'
), fallback AS (
  SELECT t.provider_id, t.subject_id, t.unique_key, rule.tag_id
  FROM {{ ref('transactions_stable') }} t
  JOIN {{ ref('tag_rules_current') }} rule ON rule.match_field = 'uncategorized'
    AND (rule.provider_id = '' OR rule.provider_id = t.provider_id)
  JOIN {{ ref('tags_current') }} tag ON tag.tag_id = rule.tag_id AND tag.tag_kind = 'group'
  WHERE NOT EXISTS (
    SELECT 1 FROM categorized c WHERE c.provider_id = t.provider_id
      AND c.subject_id = t.subject_id AND c.unique_key = t.unique_key
  )
), groups AS (
  SELECT provider_id, subject_id, unique_key, json_group_array(tag_id) AS group_tag_ids
  FROM (
    SELECT * FROM categorized
    UNION
    SELECT * FROM fallback
    ORDER BY provider_id, subject_id, unique_key, tag_id
  )
  GROUP BY provider_id, subject_id, unique_key
)
SELECT t.provider_id, t.subject_id, t.unique_key,
  CASE coalesce(m.candidate_count, 0) WHEN 0 THEN 'unmatched'
    WHEN 1 THEN 'matched' ELSE 'conflict'
  END AS merchant_status,
  m.merchant_tag_id, coalesce(m.merchant_matches, '[]') AS merchant_matches,
  coalesce(g.group_tag_ids, '[]') AS group_tag_ids, coalesce(d.rule_matches, '[]') AS rule_matches
FROM {{ ref('transactions_stable') }} t
LEFT JOIN merchants m USING (provider_id, subject_id, unique_key)
LEFT JOIN groups g USING (provider_id, subject_id, unique_key)
LEFT JOIN rule_details d USING (provider_id, subject_id, unique_key)
