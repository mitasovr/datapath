import React, {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent,
} from "react";

export const TASK_STATUSES = [
  "not_started",
  "in_progress",
  "blocked",
  "verified",
  "rejected",
] as const;

const TIMELINE_DATE_FORMATTER = new Intl.DateTimeFormat("en", {
  month: "short",
  day: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
  timeZone: "UTC",
});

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

export interface TaskCloudPackItem {
  id: string;
  width: number;
  height: number;
}

export interface TaskCloudPlacement extends TaskCloudPackItem {
  x: number;
  y: number;
  placed: boolean;
}

interface TaskCloudPackOptions {
  width: number;
  height: number;
  gap: number;
}

function stableAngle(value: string) {
  let hash = 2166136261;
  for (let index = 0; index < value.length; index += 1) {
    hash ^= value.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return ((hash >>> 0) / 4_294_967_296) * Math.PI * 2;
}

export function packTaskCloud(
  items: TaskCloudPackItem[],
  options: TaskCloudPackOptions,
  previous = new Map<string, { x: number; y: number }>(),
): TaskCloudPlacement[] {
  const { width, height, gap } = options;
  const cellSize = 64;
  const grid = new Map<string, TaskCloudPlacement[]>();
  const placed: TaskCloudPlacement[] = [];

  const bounds = (item: TaskCloudPackItem, x: number, y: number) => ({
    left: x - item.width / 2,
    right: x + item.width / 2,
    top: y - item.height / 2,
    bottom: y + item.height / 2,
  });
  const cellsFor = (rectangle: ReturnType<typeof bounds>) => {
    const keys: string[] = [];
    const firstX = Math.floor((rectangle.left - gap) / cellSize);
    const lastX = Math.floor((rectangle.right + gap) / cellSize);
    const firstY = Math.floor((rectangle.top - gap) / cellSize);
    const lastY = Math.floor((rectangle.bottom + gap) / cellSize);
    for (let x = firstX; x <= lastX; x += 1) {
      for (let y = firstY; y <= lastY; y += 1) keys.push(`${x}:${y}`);
    }
    return keys;
  };
  const fits = (item: TaskCloudPackItem, x: number, y: number) => {
    const rectangle = bounds(item, x, y);
    if (
      rectangle.left < gap || rectangle.top < gap
      || rectangle.right > width - gap || rectangle.bottom > height - gap
    ) return false;
    const candidates = new Set(cellsFor(rectangle).flatMap((key) => grid.get(key) ?? []));
    return [...candidates].every((candidate) => {
      const other = bounds(candidate, candidate.x, candidate.y);
      return (
        rectangle.right + gap <= other.left
        || other.right + gap <= rectangle.left
        || rectangle.bottom + gap <= other.top
        || other.bottom + gap <= rectangle.top
      );
    });
  };
  const commit = (item: TaskCloudPackItem, x: number, y: number) => {
    const placement = { ...item, x, y, placed: true };
    placed.push(placement);
    for (const key of cellsFor(bounds(item, x, y))) {
      grid.set(key, [...(grid.get(key) ?? []), placement]);
    }
    return placement;
  };

  return items.map((item, itemIndex) => {
    const old = previous.get(item.id);
    if (old && fits(item, old.x, old.y)) return commit(item, old.x, old.y);
    const angle = itemIndex === 0 ? 0 : stableAngle(item.id);
    for (let step = 0; step < 2400; step += 1) {
      const theta = step * 0.32;
      const radius = theta * 2.4;
      const x = width / 2 + Math.cos(theta + angle) * radius * 1.22;
      const y = height / 2 + Math.sin(theta + angle) * radius * 0.72;
      if (fits(item, x, y)) return commit(item, x, y);
      if (radius > Math.max(width, height)) break;
    }
    const fallbackCandidates: Array<{ x: number; y: number; distance: number }> = [];
    const scanStep = 4;
    for (let y = gap + item.height / 2; y <= height - gap - item.height / 2; y += scanStep) {
      for (let x = gap + item.width / 2; x <= width - gap - item.width / 2; x += scanStep) {
        fallbackCandidates.push({
          x,
          y,
          distance: Math.hypot((x - width / 2) / 1.22, (y - height / 2) / 0.72),
        });
      }
    }
    fallbackCandidates.sort((left, right) => left.distance - right.distance || left.y - right.y || left.x - right.x);
    for (const candidate of fallbackCandidates) {
      if (fits(item, candidate.x, candidate.y)) return commit(item, candidate.x, candidate.y);
    }
    return { ...item, x: width / 2, y: height / 2, placed: false };
  });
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

type TimelineScrollMetrics = Pick<HTMLElement, "clientWidth" | "scrollLeft" | "scrollWidth">;

export function timelineRightEdge(metrics: Pick<TimelineScrollMetrics, "clientWidth" | "scrollWidth">) {
  return Math.max(0, metrics.scrollWidth - metrics.clientWidth);
}

export function isTimelineAtRightEdge(metrics: TimelineScrollMetrics, threshold = 8) {
  return timelineRightEdge(metrics) - metrics.scrollLeft <= threshold;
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

const STATUS_LABELS: Record<TaskStatus, string> = {
  not_started: "Not started",
  in_progress: "In progress",
  blocked: "Blocked",
  verified: "Verified",
  rejected: "Rejected",
};

interface TaskTrackerProps {
  records: TaskTimelineRecord[];
  rowHeight?: number;
  initialTaskWidth?: number;
  timelineDayWidth?: number;
  interval?: TaskTrackerInterval;
  selectedTaskUuids?: readonly string[];
  visibleStatuses?: readonly TaskStatus[];
  detailTaskUuid?: string | null;
  onIntervalChange?: (interval: TaskTrackerInterval) => void;
  onSelectedTaskUuidsChange?: (uuids: string[]) => void;
  onVisibleStatusesChange?: (statuses: TaskStatus[]) => void;
  onDetailTaskUuidChange?: (uuid: string | null) => void;
}

export type TaskTrackerInterval = "all" | "24h" | "7d" | "30d";

const INTERVAL_DURATIONS: Record<Exclude<TaskTrackerInterval, "all">, number> = {
  "24h": 86_400_000,
  "7d": 7 * 86_400_000,
  "30d": 30 * 86_400_000,
};

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value));
}

export function formatTimelineDate(value: number) {
  return TIMELINE_DATE_FORMATTER.format(value);
}

export function placeFloatingTooltip(
  target: { left: number; right: number; top: number; bottom: number },
  viewport: { width: number; height: number },
  tooltip: { width: number; height: number },
) {
  const margin = 12;
  const gap = 8;
  const x = clamp(
    (target.left + target.right) / 2 - tooltip.width / 2,
    margin,
    Math.max(margin, viewport.width - tooltip.width - margin),
  );
  const above = target.top - tooltip.height - gap;
  if (above >= margin) {
    return { x, y: above, placement: "above" as const };
  }
  const below = target.bottom + gap;
  if (below + tooltip.height <= viewport.height - margin) {
    return { x, y: below, placement: "below" as const };
  }
  return {
    x,
    y: margin,
    placement: "above" as const,
  };
}

export function TaskTracker({
  records,
  rowHeight = 42,
  initialTaskWidth = 360,
  timelineDayWidth = 112,
  interval = "all",
  selectedTaskUuids,
  visibleStatuses,
  detailTaskUuid: controlledDetailTaskUuid,
  onIntervalChange,
  onSelectedTaskUuidsChange,
  onVisibleStatusesChange,
  onDetailTaskUuidChange,
}: TaskTrackerProps) {
  const model = useMemo(() => buildTaskTrackerModel(records), [records]);
  const [taskWidth, setTaskWidth] = useState(initialTaskWidth);
  const [collapsed, setCollapsed] = useState<Set<string>>(() => new Set());
  const [localStatuses, setLocalStatuses] = useState<Set<TaskStatus>>(() => new Set(TASK_STATUSES));
  const [localCloudSelection, setLocalCloudSelection] = useState<Set<string>>(() => new Set());
  const [localDetailTaskUuid, setLocalDetailTaskUuid] = useState<string | null>(null);
  const [cloudExpanded, setCloudExpanded] = useState(true);
  const [cloudPlacements, setCloudPlacements] = useState<TaskCloudPlacement[]>([]);
  const headerScroll = useRef<HTMLDivElement>(null);
  const timelineScroll = useRef<HTMLDivElement>(null);
  const followsCurrentTime = useRef(true);
  const trackerElement = useRef<HTMLElement>(null);
  const cloudElement = useRef<HTMLDivElement>(null);
  const floatingTooltip = useRef<HTMLDivElement>(null);
  const currentTimeLine = useRef<HTMLSpanElement>(null);
  const detailCloseButton = useRef<HTMLButtonElement>(null);
  const detailTrigger = useRef<HTMLElement | null>(null);
  const cloudButtons = useRef(new Map<string, HTMLButtonElement>());
  const previousCloudPositions = useRef(new Map<string, { x: number; y: number }>());
  const drag = useRef<{ startX: number; startWidth: number } | undefined>(undefined);
  const statuses = useMemo(
    () => visibleStatuses ? new Set(visibleStatuses) : localStatuses,
    [localStatuses, visibleStatuses],
  );
  const cloudSelection = useMemo(
    () => selectedTaskUuids ? new Set(selectedTaskUuids) : localCloudSelection,
    [localCloudSelection, selectedTaskUuids],
  );
  const knownTaskUuids = useMemo(() => new Set(model.rows.map((row) => row.uuid)), [model.rows]);
  const effectiveCloudSelection = useMemo(
    () => new Set([...cloudSelection].filter((uuid) => knownTaskUuids.has(uuid))),
    [cloudSelection, knownTaskUuids],
  );
  const detailTaskUuid = controlledDetailTaskUuid === undefined
    ? localDetailTaskUuid
    : controlledDetailTaskUuid;

  const cloudRows = useMemo(() => {
    const recent = [...model.rows]
      .sort((left, right) => right.activityAt - left.activityAt)
      .slice(0, 24);
    const referenceAt = Math.max(
      ...recent.map((row) => row.activityAt).filter(Number.isFinite),
    );
    const maximumDescendants = Math.max(1, ...model.rows.map((row) => row.totalDescendantCount));
    return recent
      .map((row) => ({
        row,
        fontSize: 11 + Math.sqrt(row.totalDescendantCount / maximumDescendants) * 15,
        opacity: taskActivityOpacity(row.activityAt, referenceAt),
      }))
      .sort((left, right) => right.fontSize - left.fontSize || right.opacity - left.opacity);
  }, [model.rows]);

  const estimatedCloudPlacements = useMemo(() => packTaskCloud(
    cloudRows.map(({ row, fontSize }, index) => ({
      id: row.uuid,
      width: Math.min(index === 0 ? 280 : 160, Math.max(row.taskId.length, row.title.length) * fontSize * 0.58 + 16),
      height: fontSize * 1.55 + 8,
    })),
    { width: 1000, height: 220, gap: 4 },
  ), [cloudRows]);
  const activeCloudPlacements = cloudPlacements.length > 0 ? cloudPlacements : estimatedCloudPlacements;
  const cloudPlacementById = new Map(activeCloudPlacements.map((placement) => [placement.id, placement]));

  const isDescendantOfCollapsed = useCallback((row: TaskTrackerRow) => {
    let parentUuid = row.parentUuid;
    const visited = new Set<string>();
    while (parentUuid && !visited.has(parentUuid)) {
      if (collapsed.has(parentUuid)) return true;
      visited.add(parentUuid);
      parentUuid = model.rows.find((candidate) => candidate.uuid === parentUuid)?.parentUuid ?? null;
    }
    return false;
  }, [collapsed, model.rows]);

  const cloudVisible = useMemo(() => (
    new Set(projectTaskRows(model.rows, effectiveCloudSelection).map((row) => row.uuid))
  ), [effectiveCloudSelection, model.rows]);

  const statusVisible = useMemo(() => {
    const visible = new Set(model.rows.filter((row) => statuses.has(row.status)).map((row) => row.uuid));
    for (const row of model.rows) {
      if (!visible.has(row.uuid)) continue;
      let parentUuid = row.parentUuid;
      while (parentUuid) {
        visible.add(parentUuid);
        parentUuid = model.rows.find((candidate) => candidate.uuid === parentUuid)?.parentUuid ?? null;
      }
    }
    return new Set([...visible].filter((uuid) => cloudVisible.has(uuid)));
  }, [cloudVisible, model.rows, statuses]);

  const rows = model.rows.filter((row) => statusVisible.has(row.uuid) && !isDescendantOfCollapsed(row));
  const detailTask = detailTaskUuid
    ? model.rows.find((row) => row.uuid === detailTaskUuid) ?? null
    : null;
  const viewStart = interval === "all"
    ? model.start
    : Math.max(model.start, model.end - INTERVAL_DURATIONS[interval]);
  const viewEnd = model.end;
  const range = Math.max(1, viewEnd - viewStart);
  const dayCount = Math.max(1, Math.round(range / 86_400_000));
  const effectiveDayWidth = Math.max(timelineDayWidth, 840 / dayCount);
  const timelineWidth = dayCount * effectiveDayWidth;
  const days = Array.from({ length: dayCount }, (_, index) => viewStart + index * 86_400_000);
  const positionNumber = (value: number) => clamp((value - viewStart) / range, 0, 1) * 100;
  const position = (value: number) => `${positionNumber(value)}%`;
  const spanWidth = (start: number, end: number) => `${Math.max(0, positionNumber(end) - positionNumber(start))}%`;
  const rootStyle = {
    "--task-column-width": `${taskWidth}px`,
    "--status-column-width": "68px",
    "--subtree-column-width": "112px",
    "--tracker-row-height": `${rowHeight}px`,
  } as CSSProperties;

  useEffect(() => {
    const element = trackerElement.current;
    if (!element) return;
    const fitTaskColumn = () => {
      const available = element.clientWidth - 68 - 112 - 220;
      if (available > 0) setTaskWidth((current) => clamp(current, 180, Math.max(180, available)));
    };
    fitTaskColumn();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(fitTaskColumn);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const line = currentTimeLine.current;
    if (!line) return;
    const updateCurrentTime = () => {
      const now = Date.now();
      const isVisible = now >= viewStart && now <= viewEnd;
      line.hidden = !isVisible;
      if (isVisible) line.style.left = position(now);
      const timeline = timelineScroll.current;
      if (timeline && followsCurrentTime.current) {
        timeline.scrollLeft = timelineRightEdge(timeline);
        if (headerScroll.current) headerScroll.current.scrollLeft = timeline.scrollLeft;
      }
    };
    updateCurrentTime();
    const interval = window.setInterval(updateCurrentTime, 60_000);
    return () => window.clearInterval(interval);
  }, [range, viewEnd, viewStart]);

  useLayoutEffect(() => {
    const timeline = timelineScroll.current;
    if (!timeline) return;
    const followRightEdge = () => {
      if (!followsCurrentTime.current) return;
      timeline.scrollLeft = timelineRightEdge(timeline);
      timeline.dataset.followCurrentTime = "true";
      if (headerScroll.current) headerScroll.current.scrollLeft = timeline.scrollLeft;
    };
    followRightEdge();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(followRightEdge);
    observer.observe(timeline);
    return () => observer.disconnect();
  }, [taskWidth, timelineWidth]);

  useEffect(() => {
    if (!detailTask) return;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    detailCloseButton.current?.focus();
    const closeOnEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") closeTaskDetails();
    };
    document.addEventListener("keydown", closeOnEscape);
    return () => {
      document.body.style.overflow = previousOverflow;
      document.removeEventListener("keydown", closeOnEscape);
    };
  }, [detailTask]);

  useLayoutEffect(() => {
    const container = cloudElement.current;
    if (!container) return;
    const layout = () => {
      const width = container.clientWidth;
      const height = container.clientHeight;
      if (width <= 0 || height <= 0) return;
      const items = cloudRows.map(({ row, fontSize }, index) => {
        const rectangle = cloudButtons.current.get(row.uuid)?.getBoundingClientRect();
        return {
          id: row.uuid,
          width: rectangle?.width || Math.min(index === 0 ? 280 : 160, Math.max(row.taskId.length, row.title.length) * fontSize * 0.58 + 16),
          height: rectangle?.height || fontSize * 1.55 + 8,
        };
      });
      const next = packTaskCloud(items, { width, height, gap: 4 }, previousCloudPositions.current);
      previousCloudPositions.current = new Map(
        next.filter((placement) => placement.placed).map((placement) => [placement.id, { x: placement.x, y: placement.y }]),
      );
      setCloudPlacements((current) => JSON.stringify(current) === JSON.stringify(next) ? current : next);
    };
    layout();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(layout);
    observer.observe(container);
    return () => observer.disconnect();
  }, [cloudRows]);

  function toggleCollapsed(uuid: string) {
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(uuid)) next.delete(uuid);
      else next.add(uuid);
      return next;
    });
  }

  function toggleStatus(status: TaskStatus) {
    const next = new Set(statuses);
    if (next.has(status)) next.delete(status);
    else next.add(status);
    if (onVisibleStatusesChange) onVisibleStatusesChange(TASK_STATUSES.filter((item) => next.has(item)));
    else setLocalStatuses(next);
  }

  function toggleCloudTask(uuid: string) {
    const next = new Set(cloudSelection);
    if (next.has(uuid)) next.delete(uuid);
    else next.add(uuid);
    if (onSelectedTaskUuidsChange) onSelectedTaskUuidsChange([...next]);
    else setLocalCloudSelection(next);
  }

  function openTaskDetails(uuid: string, trigger: HTMLElement) {
    detailTrigger.current = trigger;
    hideFloatingTooltip();
    if (onDetailTaskUuidChange) onDetailTaskUuidChange(uuid);
    else setLocalDetailTaskUuid(uuid);
  }

  function closeTaskDetails() {
    if (onDetailTaskUuidChange) onDetailTaskUuidChange(null);
    else setLocalDetailTaskUuid(null);
    window.requestAnimationFrame(() => detailTrigger.current?.focus());
  }

  function showFloatingTooltip(target: HTMLElement, content: string) {
    const tooltip = floatingTooltip.current;
    if (!tooltip) return;
    const rectangle = target.getBoundingClientRect();
    const tooltipWidth = Math.min(360, Math.max(180, window.innerWidth - 24));
    const position = placeFloatingTooltip(
      rectangle,
      { width: window.innerWidth, height: window.innerHeight },
      { width: tooltipWidth, height: 110 },
    );
    tooltip.textContent = content;
    tooltip.className = `dp-floating-tooltip is-${position.placement}`;
    tooltip.style.left = `${position.x}px`;
    tooltip.style.top = `${position.y}px`;
    tooltip.hidden = false;
    tooltip.setAttribute("aria-hidden", "false");
  }

  function hideFloatingTooltip() {
    const tooltip = floatingTooltip.current;
    if (!tooltip) return;
    tooltip.hidden = true;
    tooltip.setAttribute("aria-hidden", "true");
  }

  function setTaskHover(uuid: string, hovered: boolean) {
    const tracker = trackerElement.current;
    if (!tracker) return;
    tracker.querySelectorAll<HTMLElement>("[data-task-uuid]").forEach((element) => {
      if (element.dataset.taskUuid === uuid) element.classList.toggle("is-task-hovered", hovered);
    });
  }

  function startResize(event: PointerEvent<HTMLDivElement>) {
    drag.current = { startX: event.clientX, startWidth: taskWidth };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }

  function resize(event: PointerEvent<HTMLDivElement>) {
    if (!drag.current) return;
    setTaskWidth(clamp(drag.current.startWidth + event.clientX - drag.current.startX, 180, 620));
  }

  function resizeWithKeyboard(event: ReactKeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    setTaskWidth((current) => clamp(current + (event.key === "ArrowRight" ? 16 : -16), 180, 620));
  }

  return (
    <section className="dp-task-tracker" data-testid="task-tracker" ref={trackerElement} style={rootStyle}>
      <section className={`dp-task-cloud${cloudExpanded ? "" : " is-collapsed"}`} data-testid="task-cloud" aria-label="Recently changed tasks">
        <header>
          <div><strong>Recently changed</strong><span>What agents are working on now</span></div>
          <div className="dp-task-cloud-actions">
            {cloudExpanded ? <small>Size = descendants · intensity = activity</small> : null}
            <button
              type="button"
              aria-expanded={cloudExpanded}
              aria-label={`${cloudExpanded ? "Hide" : "Show"} recently changed tasks`}
              onClick={() => setCloudExpanded((current) => !current)}
            >
              {cloudExpanded ? "Hide" : "Show"}
            </button>
          </div>
        </header>
        {cloudExpanded ? <div className="dp-task-cloud-words" data-testid="task-cloud-layout" data-layout="spiral-pack" data-cloud-gap="4" ref={cloudElement}>
          {cloudRows.map(({ row, fontSize, opacity }) => {
              const placement = cloudPlacementById.get(row.uuid);
              return (
                <button
                  type="button"
                  key={row.uuid}
                  className={`status-text-${row.status}${effectiveCloudSelection.has(row.uuid) ? " is-selected" : ""}`}
                  aria-label={`${row.taskId} ${row.title}`}
                  aria-pressed={effectiveCloudSelection.has(row.uuid)}
                  data-task-uuid={row.uuid}
                  data-cloud-x={placement ? Math.round(placement.x) : undefined}
                  data-cloud-y={placement ? Math.round(placement.y) : undefined}
                  data-cloud-placed={placement?.placed ? "true" : "false"}
                  ref={(element) => {
                    if (element) cloudButtons.current.set(row.uuid, element);
                    else cloudButtons.current.delete(row.uuid);
                  }}
                  onClick={() => toggleCloudTask(row.uuid)}
                  onPointerEnter={() => setTaskHover(row.uuid, true)}
                  onPointerLeave={() => setTaskHover(row.uuid, false)}
                  onFocus={() => setTaskHover(row.uuid, true)}
                  onBlur={() => setTaskHover(row.uuid, false)}
                  style={{
                    left: placement ? `${placement.x}px` : "50%",
                    top: placement ? `${placement.y}px` : "50%",
                    fontSize: `${fontSize}px`,
                    opacity: placement?.placed === false ? 0 : opacity,
                    pointerEvents: placement?.placed === false ? "none" : undefined,
                    transform: "translate(-50%, -50%)",
                  }}
                >
                  <small>{row.taskId}</small><span>{row.title}</span>
                </button>
              );
            })}
        </div> : null}
      </section>

      <div className="dp-tracker-toolbar" aria-label="Task status filters">
        <label className="dp-tracker-interval">
          <span>Timeline interval</span>
          <select
            value={interval}
            onChange={(event) => onIntervalChange?.(event.currentTarget.value as TaskTrackerInterval)}
          >
            <option value="all">All time</option>
            <option value="24h">Last 24 hours</option>
            <option value="7d">Last 7 days</option>
            <option value="30d">Last 30 days</option>
          </select>
        </label>
        <strong>Status</strong>
        {TASK_STATUSES.map((status) => (
          <button
            className={statuses.has(status) ? "is-active" : ""}
            key={status}
            type="button"
            aria-pressed={statuses.has(status)}
            onClick={() => toggleStatus(status)}
          >
            <span className={`dp-status-dot status-${status}`} />{STATUS_LABELS[status]}
          </button>
        ))}
        <button
          className="dp-clear-selection"
          type="button"
          disabled={cloudSelection.size === 0}
          onClick={() => {
            if (onSelectedTaskUuidsChange) onSelectedTaskUuidsChange([]);
            else setLocalCloudSelection(new Set());
          }}
        >
          Clear selection
        </button>
      </div>

      <div className="dp-tracker-grid dp-tracker-header-row">
        <div className="dp-tree-header" data-testid="tree-header" data-sticky="top">
          <div>Task</div><div>Status</div><div>Subtree</div>
        </div>
        <div className="dp-timeline-header-viewport" data-scroll-sync="timeline" ref={headerScroll}>
          <div className="dp-timeline-canvas dp-timeline-header" data-testid="timeline-header" data-sticky="top" style={{ width: timelineWidth }}>
            {days.map((day) => <div data-day={day} key={day} style={{ width: effectiveDayWidth }}>{new Date(day).toLocaleDateString("en", { month: "short", day: "numeric", weekday: "short" })}</div>)}
          </div>
        </div>
      </div>

      <div className="dp-tracker-grid dp-tracker-body-grid">
          <div className="dp-tree-pane" data-testid="tree-pane" data-sticky="left">
            {rows.map((row, visibleIndex) => (
              <div
                className={`dp-tree-row${effectiveCloudSelection.has(row.uuid) ? " is-cloud-selected" : ""}`}
                data-testid="tree-row"
                data-task-id={row.taskId}
                data-task-uuid={row.uuid}
                data-tooltip={`${row.taskId} · ${row.title}`}
                onPointerEnter={(event) => {
                  setTaskHover(row.uuid, true);
                  showFloatingTooltip(event.currentTarget, `${row.taskId} · ${row.title}`);
                }}
                onPointerLeave={() => {
                  setTaskHover(row.uuid, false);
                  hideFloatingTooltip();
                }}
                data-row-index={visibleIndex}
                aria-current={effectiveCloudSelection.has(row.uuid) ? "true" : undefined}
                key={row.uuid}
              >
                <div className="dp-task-cell" style={{ paddingLeft: 12 + row.depth * 22 }}>
                  {row.children.length > 0 ? (
                    <button
                      className={`dp-tree-toggle${collapsed.has(row.uuid) ? "" : " is-expanded"}`}
                      type="button"
                      aria-label={`${collapsed.has(row.uuid) ? "Expand" : "Collapse"} ${row.title}`}
                      onClick={(event) => {
                        event.stopPropagation();
                        toggleCollapsed(row.uuid);
                      }}
                      onKeyDown={(event) => event.stopPropagation()}
                    >
                      <svg data-testid="tree-chevron" viewBox="0 0 16 16" aria-hidden="true">
                        <path d="M5 3.5 9.5 8 5 12.5" />
                      </svg>
                    </button>
                  ) : <span className="dp-tree-leaf">·</span>}
                  <button
                    type="button"
                    className="dp-task-id"
                    aria-label={`Select ${row.taskId} ${row.title}`}
                    aria-pressed={effectiveCloudSelection.has(row.uuid)}
                    onClick={() => toggleCloudTask(row.uuid)}
                  >
                    {row.taskId}
                  </button>
                  <button
                    type="button"
                    className="dp-task-title"
                    aria-label={`Open details for ${row.taskId} ${row.title}`}
                    title={row.title}
                    onClick={(event) => openTaskDetails(row.uuid, event.currentTarget)}
                  >
                    {row.title}
                  </button>
                </div>
                <div className="dp-status-cell" title={STATUS_LABELS[row.status]}><span className={`dp-status-dot status-${row.status}`} /></div>
                <div className="dp-subtree-cell">
                  {TASK_STATUSES.flatMap((status) => row.counts[status] ? [<span className={`status-text-${status}`} key={status}>{row.counts[status]}</span>] : []).reduce<React.ReactNode[]>((items, item, index) => [...items, ...(index ? [<span key={`slash-${index}`}>/</span>] : []), item], [])}
                  {Object.keys(row.counts).length > 0 ? <span>/</span> : null}
                  <span className="dp-subtree-total">{row.directChildCount}</span>
                  <span>/</span>
                  <span className="dp-subtree-total">{row.totalDescendantCount}</span>
                </div>
              </div>
            ))}
          </div>

          <div
            className="dp-timeline-horizontal-scroll"
            data-testid="timeline-horizontal-scroll"
            data-scroll-sync="timeline"
            data-follow-current-time="true"
            ref={timelineScroll}
            onScroll={(event) => {
              const timeline = event.currentTarget;
              if (headerScroll.current) headerScroll.current.scrollLeft = timeline.scrollLeft;
              followsCurrentTime.current = isTimelineAtRightEdge(timeline);
              timeline.dataset.followCurrentTime = String(followsCurrentTime.current);
            }}
          >
            <div className="dp-timeline-canvas" style={{ width: timelineWidth }}>
              <span className="dp-current-time-line" data-testid="current-time-line" ref={currentTimeLine} hidden aria-hidden="true" />
              <div className="dp-timeline-rows" data-testid="timeline-rows">
                {rows.map((row, visibleIndex) => (
                  <div
                    className={`dp-timeline-row${effectiveCloudSelection.has(row.uuid) ? " is-cloud-selected" : ""}`}
                    data-testid="timeline-row"
                    data-task-id={row.taskId}
                    data-task-uuid={row.uuid}
                    data-row-index={visibleIndex}
                    aria-current={effectiveCloudSelection.has(row.uuid) ? "true" : undefined}
                    key={row.uuid}
                    onPointerEnter={() => setTaskHover(row.uuid, true)}
                    onPointerLeave={() => setTaskHover(row.uuid, false)}
                  >
                    {days.map((day) => <i className="dp-timeline-gridline" data-day={day} key={day} style={{ left: position(day) }} />)}
                    {row.timeline.kind === "parent" && row.timeline.start !== undefined && row.timeline.end !== undefined ? (
                      <span
                        className="dp-parent-bar"
                        tabIndex={0}
                        data-tooltip={`${row.taskId} · ${row.title}\nTask and child span · ${formatTimelineDate(row.timeline.start)} – ${formatTimelineDate(row.timeline.end)}`}
                        onPointerEnter={(event) => showFloatingTooltip(event.currentTarget, event.currentTarget.dataset.tooltip ?? "")}
                        onPointerLeave={hideFloatingTooltip}
                        onFocus={(event) => {
                          setTaskHover(row.uuid, true);
                          showFloatingTooltip(event.currentTarget, event.currentTarget.dataset.tooltip ?? "");
                        }}
                        onBlur={() => {
                          setTaskHover(row.uuid, false);
                          hideFloatingTooltip();
                        }}
                        style={{ left: position(row.timeline.start), width: spanWidth(row.timeline.start, row.timeline.end) }}
                      />
                    ) : null}
                    {row.timeline.segments.map((segment) => (
                      <span
                        className={`dp-status-segment status-${segment.status}`}
                        tabIndex={0}
                        data-tooltip={`${row.taskId} · ${row.title}\n${STATUS_LABELS[segment.status]} · ${formatTimelineDate(segment.start)} – ${formatTimelineDate(segment.end)}`}
                        onPointerEnter={(event) => showFloatingTooltip(event.currentTarget, event.currentTarget.dataset.tooltip ?? "")}
                        onPointerLeave={hideFloatingTooltip}
                        onFocus={(event) => {
                          setTaskHover(row.uuid, true);
                          showFloatingTooltip(event.currentTarget, event.currentTarget.dataset.tooltip ?? "");
                        }}
                        onBlur={() => {
                          setTaskHover(row.uuid, false);
                          hideFloatingTooltip();
                        }}
                        key={`${segment.start}-${segment.status}`}
                        style={{ left: position(segment.start), width: spanWidth(segment.start, segment.end) }}
                      />
                    ))}
                    {row.events.map((event) => (
                      <span
                        className={`dp-event-tick status-${event.status}`}
                        tabIndex={0}
                        data-tooltip={`${row.taskId} · ${row.title}\n${event.label} · ${formatTimelineDate(event.at)}`}
                        onPointerEnter={(pointerEvent) => showFloatingTooltip(pointerEvent.currentTarget, pointerEvent.currentTarget.dataset.tooltip ?? "")}
                        onPointerLeave={hideFloatingTooltip}
                        onFocus={(focusEvent) => {
                          setTaskHover(row.uuid, true);
                          showFloatingTooltip(focusEvent.currentTarget, focusEvent.currentTarget.dataset.tooltip ?? "");
                        }}
                        onBlur={() => {
                          setTaskHover(row.uuid, false);
                          hideFloatingTooltip();
                        }}
                        key={`${event.at}-${event.label}`}
                        style={{ left: position(event.at) }}
                      />
                    ))}
                  </div>
                ))}
              </div>
            </div>
          </div>
      </div>

      {detailTask ? (
        <div
          className="dp-task-detail-backdrop"
          data-testid="task-detail-backdrop"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) closeTaskDetails();
          }}
        >
          <section
            aria-label={`${detailTask.taskId} ${detailTask.title}`}
            aria-modal="true"
            className="dp-task-detail-dialog"
            role="dialog"
          >
            <header>
              <div>
                <small>{detailTask.taskId}</small>
                <h2>{detailTask.title}</h2>
              </div>
              <button
                aria-label="Close task details"
                onClick={closeTaskDetails}
                ref={detailCloseButton}
                type="button"
              >
                ×
              </button>
            </header>
            <div className="dp-task-detail-status">
              <span className={`dp-status-dot status-${detailTask.status}`} />
              {STATUS_LABELS[detailTask.status]}
            </div>
            <div className="dp-task-detail-description">
              {detailTask.description?.trim() || "No description provided."}
            </div>
          </section>
        </div>
      ) : null}

      <div
        aria-hidden="true"
        className="dp-floating-tooltip"
        data-testid="floating-tooltip"
        hidden
        ref={floatingTooltip}
        role="tooltip"
      />

      <div
        className="dp-tree-resizer"
        role="separator"
        aria-label="Resize task tree"
        aria-orientation="vertical"
        aria-valuemin={180}
        aria-valuemax={620}
        aria-valuenow={taskWidth}
        tabIndex={0}
        onPointerDown={startResize}
        onPointerMove={resize}
        onPointerUp={() => { drag.current = undefined; }}
        onKeyDown={resizeWithKeyboard}
      />
    </section>
  );
}
