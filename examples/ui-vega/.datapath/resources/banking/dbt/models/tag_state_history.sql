{{ config(materialized='view') }}

WITH events AS (
  SELECT 'tag' AS stream, tag_id AS record_id, field, value,
    NULL AS tag_id, NULL AS provider_id, NULL AS child_tag_id, NULL AS parent_tag_id,
    NULL AS match_field, NULL AS deleted, uuid, created_at, rowid AS event_order
  FROM {{ ref('tag_events') }}
  UNION ALL
  SELECT 'rule', rule_id, NULL, pattern, tag_id, provider_id, NULL, NULL,
    match_field, deleted, uuid, created_at, rowid
  FROM {{ ref('tag_rule_events') }}
  UNION ALL
  SELECT 'link', link_id, NULL, NULL, NULL, NULL, child_tag_id, parent_tag_id,
    NULL, deleted, uuid, created_at, rowid
  FROM {{ ref('tag_link_events') }}
)
SELECT stream, record_id, field, value, tag_id, provider_id, child_tag_id, parent_tag_id,
  match_field, deleted, uuid, created_at AS valid_from,
  lead(created_at) OVER (
    PARTITION BY stream, record_id, field ORDER BY created_at, event_order
  ) AS valid_to
FROM events
