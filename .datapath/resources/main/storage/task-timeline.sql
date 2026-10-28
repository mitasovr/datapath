WITH change_points AS (
  SELECT DISTINCT coalesce(task_uuid, uuid) AS task_uuid, effective_at
  FROM task_events
),
snapshots AS (
  SELECT
    change_points.task_uuid AS uuid,
    change_points.effective_at,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'title' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS title,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'kind' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS kind,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'parent_uuid' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS parent_uuid,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'status' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS status,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'planned_start' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS planned_start,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'planned_end' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS planned_end,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'description' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS description,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'source' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS source,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'order_key' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS order_key,
    (SELECT value FROM task_events event WHERE coalesce(event.task_uuid, event.uuid) = change_points.task_uuid AND event.field = 'deleted' AND event.effective_at <= change_points.effective_at ORDER BY event.effective_at DESC, event.rowid DESC LIMIT 1) AS deleted
  FROM change_points
),
ranked_snapshots AS (
  SELECT
    snapshots.*,
    coalesce(
      (
        SELECT min(event.effective_at)
        FROM task_events event
        WHERE coalesce(event.task_uuid, event.uuid) = snapshots.uuid
          AND event.field = 'status'
          AND event.value = coalesce(snapshots.status, 'not_started')
          AND event.effective_at <= snapshots.effective_at
      ),
      (
        SELECT min(event.effective_at)
        FROM task_events event
        WHERE coalesce(event.task_uuid, event.uuid) = snapshots.uuid
          AND event.effective_at <= snapshots.effective_at
      )
    ) AS status_first_at
  FROM snapshots
)
SELECT
  uuid,
  'DP-' || upper(substr(uuid, 1, 5)) AS task_id,
  effective_at,
  title,
  coalesce(kind, 'task_bug') AS kind,
  parent_uuid,
  coalesce(status, 'not_started') AS status,
  planned_start,
  planned_end,
  description,
  source,
  coalesce(order_key, uuid) AS order_key,
  status_first_at,
  printf(
    '%02d|%s|%s',
    CASE coalesce(status, 'not_started')
      WHEN 'verified' THEN 1
      WHEN 'in_progress' THEN 2
      WHEN 'blocked' THEN 3
      WHEN 'rejected' THEN 4
      ELSE 5
    END,
    status_first_at,
    coalesce(order_key, uuid)
  ) AS timeline_sort_key,
  CASE coalesce(kind, 'task_bug')
    WHEN 'milestone' THEN 'DP-' || upper(substr(uuid, 1, 5)) || ' · ' || title
    WHEN 'user_story' THEN '└─ DP-' || upper(substr(uuid, 1, 5)) || ' · ' || title
    WHEN 'feature' THEN '└─── DP-' || upper(substr(uuid, 1, 5)) || ' · ' || title
    ELSE '└───── DP-' || upper(substr(uuid, 1, 5)) || ' · ' || title
  END AS display_title
FROM ranked_snapshots
WHERE title IS NOT NULL AND coalesce(deleted, '0') <> '1'
