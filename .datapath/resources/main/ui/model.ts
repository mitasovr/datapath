export const TASK_STATUSES = [
  "not_started",
  "in_progress",
  "blocked",
  "verified",
  "rejected",
] as const;

export type TaskStatus = typeof TASK_STATUSES[number];

export interface TaskTimelineRecord {
  event_uuid: string;
  uuid: string;
  task_id: string;
  created_at: string;
  event_order: string;
  field: string;
  value: string | null;
}

interface StatusSegment {
  status: TaskStatus;
  start: number;
  end: number;
}

interface TimelineEvent {
  at: number;
  status: TaskStatus;
  label: string;
}

interface LeafTimeline {
  kind: "leaf";
  start?: number;
  end?: number;
  segments: StatusSegment[];
}

interface ParentTimeline {
  kind: "parent";
  start?: number;
  end?: number;
  segments: [];
}

export interface TaskTrackerRow {
  uuid: string;
  taskId: string;
  title: string;
  description: string | null;
  parentUuid: string | null;
  depth: number;
  rowIndex: number;
  status: TaskStatus;
  children: string[];
  directChildCount: number;
  totalDescendantCount: number;
  activityAt: number;
  counts: Partial<Record<TaskStatus, number>>;
  events: TimelineEvent[];
  ownStatusSpan?: [number, number];
  timeline: LeafTimeline | ParentTimeline;
}

export interface TaskTrackerModel {
  rows: TaskTrackerRow[];
  start: number;
  end: number;
}

export function projectTaskRows(rows: TaskTrackerRow[], selection: ReadonlySet<string>) {
  if (selection.size === 0) return rows;
  const byId = new Map(rows.map((row) => [row.uuid, row]));
  const visible = new Set<string>();
  const expanded = new Set<string>();
  const addSubtree = (uuid: string) => {
    if (expanded.has(uuid)) return;
    const row = byId.get(uuid);
    if (!row) return;
    expanded.add(uuid);
    visible.add(uuid);
    row.children.forEach(addSubtree);
  };
  for (const uuid of selection) {
    addSubtree(uuid);
    let parentUuid = byId.get(uuid)?.parentUuid ?? null;
    const visited = new Set<string>();
    while (parentUuid && !visited.has(parentUuid)) {
      visited.add(parentUuid);
      visible.add(parentUuid);
      parentUuid = byId.get(parentUuid)?.parentUuid ?? null;
    }
  }
  return rows.filter((row) => visible.has(row.uuid));
}

export function taskActivityOpacity(activityAt: number, referenceAt = Date.now()) {
  if (!Number.isFinite(activityAt) || !Number.isFinite(referenceAt)) return 0.2;
  const age = Math.max(0, referenceAt - activityAt);
  const hour = 3_600_000;
  if (age <= hour) return 1;
  if (age <= 8 * hour) return 0.6;
  if (age <= 24 * hour) return 0.4;
  return 0.2;
}

function timestamp(value: string) {
  return Date.parse(value);
}

export function buildTaskTrackerModel(records: TaskTimelineRecord[]): TaskTrackerModel {
  if (records.length === 0) {
    const now = Date.now();
    return { rows: [], start: now - 86_400_000, end: now };
  }

  interface TaskState {
    uuid: string;
    taskId: string;
    title: string | null;
    description: string | null;
    parentUuid: string | null;
    status: TaskStatus;
    deleted: boolean;
    createdAt: number;
    activityAt: number;
    statusChanges: Array<{ at: number; status: TaskStatus }>;
    events: TimelineEvent[];
  }

  const orderedEvents = [...records].sort((left, right) => (
    timestamp(left.created_at) - timestamp(right.created_at)
    || left.event_order.localeCompare(right.event_order)
  ));
  const states = new Map<string, TaskState>();
  for (const record of orderedEvents) {
    const at = timestamp(record.created_at);
    const state = states.get(record.uuid) ?? {
      uuid: record.uuid,
      taskId: record.task_id,
      title: null,
      description: null,
      parentUuid: null,
      status: "not_started",
      deleted: false,
      createdAt: at,
      activityAt: at,
      statusChanges: [],
      events: [],
    };
    if (record.field === "title") state.title = record.value;
    else if (record.field === "description") state.description = record.value;
    else if (record.field === "related_uuid" || record.field === "parent_uuid") state.parentUuid = record.value;
    else if (record.field === "deleted") state.deleted = record.value === "1" || record.value === "true";
    else if (record.field === "status" && TASK_STATUSES.includes(record.value as TaskStatus)) {
      state.status = record.value as TaskStatus;
      state.statusChanges.push({ at, status: state.status });
    }
    state.activityAt = at;
    state.events.push({
      at,
      status: state.status,
      label: `${record.field}${record.value === null ? "" : ` · ${record.value}`}`,
    });
    states.set(record.uuid, state);
  }

  const visibleStates = new Map(
    [...states].filter(([, state]) => state.title !== null && !state.deleted),
  );
  for (const state of visibleStates.values()) {
    if (!state.parentUuid || !visibleStates.has(state.parentUuid)) {
      state.parentUuid = null;
      continue;
    }
    const visited = new Set([state.uuid]);
    let ancestorUuid: string | null = state.parentUuid;
    while (ancestorUuid) {
      if (visited.has(ancestorUuid)) {
        state.parentUuid = null;
        break;
      }
      visited.add(ancestorUuid);
      ancestorUuid = visibleStates.get(ancestorUuid)?.parentUuid ?? null;
    }
  }

  const children = new Map<string, string[]>();
  for (const state of visibleStates.values()) {
    if (state.parentUuid) children.set(state.parentUuid, [...(children.get(state.parentUuid) ?? []), state.uuid]);
  }
  const compareStates = (leftUuid: string, rightUuid: string) => {
    const left = visibleStates.get(leftUuid)!;
    const right = visibleStates.get(rightUuid)!;
    return left.createdAt - right.createdAt || left.uuid.localeCompare(right.uuid);
  };
  for (const childIds of children.values()) childIds.sort(compareStates);
  const orderedTaskIds: Array<{ uuid: string; depth: number }> = [];
  const appendTask = (uuid: string, depth: number, visited = new Set<string>()) => {
    if (visited.has(uuid)) return;
    orderedTaskIds.push({ uuid, depth });
    const nextVisited = new Set(visited).add(uuid);
    for (const childUuid of children.get(uuid) ?? []) appendTask(childUuid, depth + 1, nextVisited);
  };
  const roots = [...visibleStates.values()].filter((state) => !state.parentUuid).map((state) => state.uuid).sort(compareStates);
  for (const rootUuid of roots) appendTask(rootUuid, 0);
  for (const uuid of [...visibleStates.keys()].sort(compareStates)) {
    if (!orderedTaskIds.some((task) => task.uuid === uuid)) appendTask(uuid, 0);
  }

  const rowsById = new Map<string, TaskTrackerRow>();
  orderedTaskIds.forEach(({ uuid, depth }, rowIndex) => {
    const task = visibleStates.get(uuid)!;
    const taskChildren = children.get(uuid) ?? [];
    const segments = taskChildren.length === 0
      ? task.statusChanges.slice(0, -1).map((change, index) => ({
          status: change.status,
          start: change.at,
          end: task.statusChanges[index + 1]!.at,
        }))
      : [];
    const ownStatusSpan: [number, number] | undefined = task.statusChanges.length >= 2
      ? [task.statusChanges[0]!.at, task.statusChanges.at(-1)!.at]
      : undefined;
    rowsById.set(uuid, {
      uuid,
      taskId: task.taskId,
      title: task.title!,
      description: task.description,
      parentUuid: task.parentUuid,
      depth,
      rowIndex,
      status: task.status,
      children: taskChildren,
      directChildCount: taskChildren.length,
      totalDescendantCount: 0,
      activityAt: task.activityAt,
      counts: {},
      events: task.events,
      ownStatusSpan,
      timeline: taskChildren.length === 0 ? {
        kind: "leaf",
        start: segments[0]?.start,
        end: segments.at(-1)?.end,
        segments,
      } : { kind: "parent", segments: [] },
    });
  });

  for (const row of rowsById.values()) {
    for (const childId of row.children) {
      const status = rowsById.get(childId)!.status;
      row.counts[status] = (row.counts[status] ?? 0) + 1;
    }
  }

  const countDescendants = (row: TaskTrackerRow, visiting = new Set<string>()): number => {
    if (visiting.has(row.uuid)) return 0;
    const nextVisiting = new Set(visiting).add(row.uuid);
    return row.children.reduce((total, childId) => {
      const child = rowsById.get(childId)!;
      return total + 1 + countDescendants(child, nextVisiting);
    }, 0);
  };
  for (const row of rowsById.values()) row.totalDescendantCount = countDescendants(row);

  const resolveParentSpan = (row: TaskTrackerRow, visiting = new Set<string>()): [number, number] | undefined => {
    if (row.timeline.kind === "leaf") {
      return row.timeline.start === undefined || row.timeline.end === undefined
        ? undefined
        : [row.timeline.start, row.timeline.end];
    }
    if (visiting.has(row.uuid)) return undefined;
    const nextVisiting = new Set(visiting).add(row.uuid);
    const spans = row.children.flatMap((childId) => {
      const span = resolveParentSpan(rowsById.get(childId)!, nextVisiting);
      return span ? [span] : [];
    });
    if (row.ownStatusSpan) spans.push(row.ownStatusSpan);
    if (spans.length === 0) return undefined;
    const start = Math.min(...spans.map((span) => span[0]));
    const end = Math.max(...spans.map((span) => span[1]));
    row.timeline.start = start;
    row.timeline.end = end;
    return [start, end];
  };
  for (const row of rowsById.values()) resolveParentSpan(row);

  const eventTimes = records.map((record) => timestamp(record.created_at)).filter(Number.isFinite);
  const spanTimes = [...rowsById.values()].flatMap((row) => (
    row.timeline.start === undefined || row.timeline.end === undefined
      ? [] : [row.timeline.start, row.timeline.end]
  ));
  const allTimes = [...eventTimes, ...spanTimes];
  const rawStart = Math.min(...allTimes);
  const rawEnd = Math.max(...allTimes);
  const day = 86_400_000;
  const padding = Math.max(day, (rawEnd - rawStart) * 0.08);
  const start = Math.floor((rawStart - padding) / day) * day;
  const end = Math.max(start + day, Math.ceil((rawEnd + padding) / day) * day);
  return { rows: [...rowsById.values()], start, end };
}

export const STATUS_LABELS: Record<TaskStatus, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  blocked: "Blocked",
  verified: "Verified",
  rejected: "Rejected",
};

export type TaskTrackerInterval = "all" | "24h" | "7d" | "30d";

export const INTERVAL_DURATIONS: Record<Exclude<TaskTrackerInterval, "all">, number> = {
  "24h": 86_400_000,
  "7d": 7 * 86_400_000,
  "30d": 30 * 86_400_000,
};

export function formatTimelineDate(value: number) {
  const date = new Date(value);
  return date.toUTCString().slice(5, 11) + " " + date.toISOString().slice(11, 16);
}
