WITH RECURSIVE
events AS MATERIALIZED (
  SELECT rowid, coalesce(task_uuid, uuid) AS task_uuid, field, value, effective_at
  FROM task_events
),
event_history AS MATERIALIZED (
  SELECT events.*,
    lead(effective_at) OVER (PARTITION BY task_uuid, field ORDER BY effective_at, rowid) AS valid_until
  FROM events
),
relationship_history AS MATERIALIZED (
  SELECT events.*,
    lead(effective_at) OVER (PARTITION BY task_uuid ORDER BY effective_at, rowid) AS valid_until
  FROM events
  WHERE field IN ('related_uuid', 'parent_uuid')
),
first_seen AS MATERIALIZED (
  SELECT task_uuid AS uuid, min(effective_at) AS task_created_at
  FROM events
  GROUP BY task_uuid
),
affected_nodes(effective_at, uuid, depth, path) AS (
  SELECT effective_at, task_uuid, 0, '|' || task_uuid || '|'
  FROM events
  UNION ALL
  SELECT affected_nodes.effective_at, forward.value, affected_nodes.depth + 1,
    affected_nodes.path || forward.value || '|'
  FROM affected_nodes
  JOIN relationship_history forward
    ON forward.task_uuid = affected_nodes.uuid
   AND forward.effective_at <= affected_nodes.effective_at
   AND (forward.valid_until IS NULL OR forward.valid_until > affected_nodes.effective_at)
  WHERE affected_nodes.depth < 5
    AND forward.value IS NOT NULL
    AND instr(affected_nodes.path, '|' || forward.value || '|') = 0
  UNION ALL
  SELECT affected_nodes.effective_at, reverse.task_uuid, affected_nodes.depth + 1,
    affected_nodes.path || reverse.task_uuid || '|'
  FROM affected_nodes
  JOIN relationship_history reverse
    ON reverse.value = affected_nodes.uuid
   AND reverse.effective_at <= affected_nodes.effective_at
   AND (reverse.valid_until IS NULL OR reverse.valid_until > affected_nodes.effective_at)
  WHERE affected_nodes.depth < 5
    AND instr(affected_nodes.path, '|' || reverse.task_uuid || '|') = 0
),
change_points AS MATERIALIZED (
  SELECT DISTINCT uuid, effective_at
  FROM affected_nodes
  WHERE uuid IS NOT NULL
),
snapshots AS MATERIALIZED (
  SELECT point.uuid, point.effective_at, first_seen.task_created_at,
    title.value AS title,
    relationship.value AS related_uuid,
    coalesce(status.value, 'not_started') AS status,
    planned_start.value AS planned_start,
    planned_end.value AS planned_end,
    description.value AS description,
    source.value AS source,
    deleted.value AS deleted,
    coalesce(status.effective_at, first_seen.task_created_at) AS status_first_at
  FROM change_points point
  JOIN first_seen ON first_seen.uuid = point.uuid
  LEFT JOIN event_history title
    ON title.task_uuid = point.uuid AND title.field = 'title'
   AND title.effective_at <= point.effective_at
   AND (title.valid_until IS NULL OR title.valid_until > point.effective_at)
  LEFT JOIN relationship_history relationship
    ON relationship.task_uuid = point.uuid
   AND relationship.effective_at <= point.effective_at
   AND (relationship.valid_until IS NULL OR relationship.valid_until > point.effective_at)
  LEFT JOIN event_history status
    ON status.task_uuid = point.uuid AND status.field = 'status'
   AND status.effective_at <= point.effective_at
   AND (status.valid_until IS NULL OR status.valid_until > point.effective_at)
  LEFT JOIN event_history planned_start
    ON planned_start.task_uuid = point.uuid AND planned_start.field = 'planned_start'
   AND planned_start.effective_at <= point.effective_at
   AND (planned_start.valid_until IS NULL OR planned_start.valid_until > point.effective_at)
  LEFT JOIN event_history planned_end
    ON planned_end.task_uuid = point.uuid AND planned_end.field = 'planned_end'
   AND planned_end.effective_at <= point.effective_at
   AND (planned_end.valid_until IS NULL OR planned_end.valid_until > point.effective_at)
  LEFT JOIN event_history description
    ON description.task_uuid = point.uuid AND description.field = 'description'
   AND description.effective_at <= point.effective_at
   AND (description.valid_until IS NULL OR description.valid_until > point.effective_at)
  LEFT JOIN event_history source
    ON source.task_uuid = point.uuid AND source.field = 'source'
   AND source.effective_at <= point.effective_at
   AND (source.valid_until IS NULL OR source.valid_until > point.effective_at)
  LEFT JOIN event_history deleted
    ON deleted.task_uuid = point.uuid AND deleted.field = 'deleted'
   AND deleted.effective_at <= point.effective_at
   AND (deleted.valid_until IS NULL OR deleted.valid_until > point.effective_at)
),
visible_snapshots AS MATERIALIZED (
  SELECT * FROM snapshots
  WHERE title IS NOT NULL AND coalesce(deleted, '0') <> '1'
),
display_ancestry(effective_at, origin_uuid, uuid, depth, visited, relationship_path, hierarchy_sort_key) AS (
  SELECT effective_at, uuid, uuid, 0, '|' || uuid || '|',
    'DP-' || upper(substr(uuid, 1, 5)) || ' · ' || title,
    task_created_at || '|' || uuid
  FROM visible_snapshots
  UNION ALL
  SELECT display_ancestry.effective_at, display_ancestry.origin_uuid, parent.uuid,
    display_ancestry.depth + 1,
    display_ancestry.visited || parent.uuid || '|',
    'DP-' || upper(substr(parent.uuid, 1, 5)) || ' · ' || parent.title || ' → ' || display_ancestry.relationship_path,
    parent.task_created_at || '|' || parent.uuid || '/' || display_ancestry.hierarchy_sort_key
  FROM display_ancestry
  JOIN visible_snapshots child
    ON child.effective_at = display_ancestry.effective_at
   AND child.uuid = display_ancestry.uuid
  JOIN visible_snapshots parent
    ON parent.effective_at = display_ancestry.effective_at
   AND parent.uuid = child.related_uuid
  WHERE display_ancestry.depth < 100
    AND instr(display_ancestry.visited, '|' || parent.uuid || '|') = 0
),
display_context AS MATERIALIZED (
  SELECT effective_at, origin_uuid AS uuid, depth AS relationship_depth, relationship_path, hierarchy_sort_key
  FROM (
    SELECT display_ancestry.*,
      row_number() OVER (
        PARTITION BY effective_at, origin_uuid
        ORDER BY depth DESC
      ) AS ancestry_rank
    FROM display_ancestry
  ) ranked_ancestry
  WHERE ancestry_rank = 1
),
timeline_bounds AS (
  SELECT min(effective_at) AS timeline_start_at, max(effective_at) AS timeline_end_at
  FROM events
)
SELECT
  node.uuid,
  'DP-' || upper(substr(node.uuid, 1, 5)) AS task_id,
  node.effective_at,
  node.task_created_at,
  node.task_created_at || '|' || node.uuid AS creation_sort_key,
  display_context.hierarchy_sort_key,
  node.title,
  CASE
    WHEN display_context.relationship_depth = 0 THEN ''
    ELSE replace(hex(zeroblob(display_context.relationship_depth - 1)), '00', '│  ') || '└─ '
  END || 'DP-' || upper(substr(node.uuid, 1, 5)) || ' · ' || node.title AS display_title,
  node.related_uuid,
  cast(display_context.relationship_depth AS text) AS relationship_depth,
  display_context.relationship_path,
  CASE WHEN EXISTS (
    SELECT 1
    FROM visible_snapshots child
    WHERE child.effective_at = node.effective_at
      AND child.related_uuid = node.uuid
  ) THEN '1' ELSE '0' END AS has_children,
  node.status,
  node.planned_start,
  node.planned_end,
  node.description,
  node.source,
  node.status_first_at,
  timeline_bounds.timeline_start_at,
  timeline_bounds.timeline_end_at
FROM visible_snapshots node
JOIN display_context
  ON display_context.effective_at = node.effective_at
 AND display_context.uuid = node.uuid
CROSS JOIN timeline_bounds
