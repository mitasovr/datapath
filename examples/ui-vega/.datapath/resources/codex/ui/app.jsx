import {TreeCell} from "./Worktrees";
import {Detail} from "./detail";
import {chartPoints, day, week} from "./week";
import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import limitsQuery from "../graphql/limits.graphql";
import sessionsQuery from "../graphql/sessions.graphql";
import styles from "./sessions.module.css";

const size = 12;
const months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
const pad = n => String(n).padStart(2, "0");
function formatDate(value) {
  const d = new Date(value);
  if (!Number.isFinite(d.getTime())) return "—";
  return d.getDate() + " " + months[d.getMonth()] + " " + d.getFullYear() +
    " · " + pad(d.getHours()) + ":" + pad(d.getMinutes());
}

function Catalog({items, open}) {
  const [archived, setArchived] = useState(false);
  const [project, setProject] = useState(null);
  const [page, setPage] = useState(0);
  const archivedCount = items.filter(s => s.archived).length;
  const rows = items.filter(s => !!s.archived === archived && (!project || s.project === project))
    .sort((a, b) => b.updated_at - a.updated_at || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const pages = Math.ceil(rows.length / size);
  const index = Math.max(0, Math.min(page, pages - 1));
  function reset() {
    setPage(0);
  }
  return <section>
    <div className={styles.filters}>
      {[false, true].map(flag => <button key={String(flag)}
        className={flag === archived ? styles.selected : ""}
        onClick={() => {setArchived(flag); setProject(null); reset();}}>
        {flag ? "Archived" : "Active"} <b>{flag ? archivedCount : items.length - archivedCount}</b>
      </button>)}
      {project && <button onClick={() => {setProject(null); reset();}}>{project} ×</button>}
    </div>

    {!rows.length ? <p>No sessions in this group.</p> : <>
      <div className={styles.labels}><span>Session</span><span>Project</span><span>Worktree</span><span>Updated ↓</span></div>
      {rows.slice(index * size, (index + 1) * size).map(s =>
        <article key={s.id}>
          <div className={styles.row}>
            <button className={styles.name} onClick={() => open(s.id)}>
              {s.name || "Session " + s.id.slice(-8)}
            </button>
            <div>{s.project ? <button className={styles.project} title="Show sessions for this project"
              onClick={() => {setProject(s.project); reset();}}>{s.project}</button> : "—"}</div>
            <TreeCell trees={s.worktrees} open={()=>open(s.id)}/>
            <span className={styles.date}>{s.updated_at ? formatDate(s.updated_at) : "—"}</span>
          </div>
        </article>)}
      <footer>
        <span>{index * size + 1}–{Math.min(rows.length, (index + 1) * size)} of {rows.length}</span>
        <button className={!index ? styles.muted : ""} onClick={() => index > 0 && setPage(index - 1)}>Previous</button>
        <button className={index + 1 >= pages ? styles.muted : ""} onClick={() => index + 1 < pages && setPage(index + 1)}>Next</button>
      </footer>
    </>}
  </section>;
}

function useSnapshot(request, query, field, failure) {
  const [snapshot, setSnapshot] = useState(null);
  const [error, setError] = useState("");

  const [busy, setBusy] = useState(true);

  useEffect(() => {
    setError("");
    setBusy(true);
    let active = true;
    let timer;
    const deadline = Date.now() + 210000;
    async function load() {
      try {
        const response = await fetch("/graphql", {
          method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({query}),
        });
        if (!response.ok) throw Error("Could not load data.");
        const {data, errors} = await response.json();
        const rows = data?.[field];
        if (errors?.length || !Array.isArray(rows)) throw Error("Could not load data.");
        if (!active) return;
        const row = rows[0];
        if (row?.status === "pending" || (request && row?.request_id !== request)) {
          if (Date.now() > deadline) throw Error("Refresh is taking longer than expected. Reload the page to check progress.");
          if (row) setSnapshot(old => old || {items: JSON.parse(row.items), stamp: row.refreshed_at});
          timer = setTimeout(load, 1500);
          return;
        }
        setSnapshot({items: JSON.parse(row?.items || "[]"), stamp: row?.refreshed_at});
        if (row?.status === "failed") setError(failure);
        setBusy(false);
      } catch (e) {
        if (active) {setError(e.message); setBusy(false);}
      }
    }
    load();
    return () => {active = false; clearTimeout(timer);};
  }, [request, query, field, failure]);

  return {snapshot, error, busy};
}

function period(row) {
  const minutes = row.duration_minutes;
  if (!minutes) return row.window === "primary" ? "Primary" : "Secondary";
  if (minutes === 10080) return "Weekly limit";
  if (minutes % 1440 === 0) return minutes === 1440 ? "1 day" : minutes / 1440 + " days";
  if (minutes % 60 === 0) return minutes / 60 + " hr";
  return minutes + " min";
}

function WeeklyChart({points, reset}) {
  const {start, end, forecast} = week(points);
  const last = points[points.length - 1];
  const anchor = start ?? last.t;
  const left = anchor - day;
  const right = Math.max(end ?? anchor + 7 * day, last.t);
  const showReset = reset > left && reset <= right;
  const x = t => (t - left) / (right - left) * 100 + "%";
  const y = used => 100 - used + "%";
  const visible = chartPoints(points.filter(p => p.t >= left), anchor);
  const before = points.filter(p => p.t < anchor && p.used > 0).pop();
  const ticks = Array.from({length: 9}, (_, i) => left + i * day);
  function segment(a, b, color, width, name) {
    return <line x1={x(a.t)} y1={y(a.used)} x2={x(b.t)} y2={y(b.used)}
      stroke={color} strokeWidth={width} className={name}/>;
  }
  return <>
    <div className={styles.legend}>
      <span>Usage</span><span>Even pace</span><span>Forecast</span>
      {showReset && <span className={styles.resetKey}>Codex reset</span>}
      {before && <span>Usage before reset · {before.used}%</span>}
    </div>
    <div className={styles.plot}>
      <div className={styles.scale}>{[100,75,50,25,0].map(n => <span key={n}>{n}%</span>)}</div>
      <svg width="100%" height="180">
        <rect width={x(anchor)} height="100%" fill="#edf1f0"/>
        {[0,25,50,75,100].map(n => <line key={n} x1="0%" x2="100%" y1={y(n)} y2={y(n)} stroke="#dce6e1"/>)}
        {ticks.map(t => <line key={t} x1={x(t)} x2={x(t)} y1="0%" y2="100%"
          stroke={t === anchor || t === end ? "#82968c" : "#dce6e1"}/>)}
        {showReset && <line x1={x(reset)} x2={x(reset)} y1="0%" y2="100%" stroke="#9d578c" strokeWidth="2"/>}
        {start !== null && segment({t:start,used:0},{t:end,used:100},"#6476bb",2,styles.even)}
        {forecast && segment(last,forecast,"#c06517",2.5,styles.projection)}
        {visible.map((p,i) => <g key={i}>
          {i > 0 && segment(visible[i-1],p,"#147657",2.5)}
          <circle cx={x(p.t)} cy={y(p.used)} r={p === last ? 5 : 3} fill="#147657" stroke="#fff" strokeWidth="1">
            <title>{formatDate(p.t)} · {p.used}%</title>
          </circle>
        </g>)}
      </svg>
      <div className={styles.days}>{ticks.map((t,i) => {
        const d = new Date(t);
        return <span key={t}>{i === 0 ? "−1" : d.getDate()+" "+months[d.getMonth()]}</span>;
      })}</div>
    </div>
    <div className={styles.note}>
      <span>{start === null ? "Waiting for the first nonzero reading" : "Estimated start · " + formatDate(start)}</span>
      <span>{forecast ? (reset && reset < forecast.t ? "Without a reset · " : "Forecast · ") +
        (forecast.used >= 100 ? "100% by " + formatDate(forecast.t)
        : Math.round(forecast.used * 10) / 10 + "% by the end of the week")
        : end && last.t >= end ? "No drop in usage yet" : "A forecast requires two readings this week"}</span>
    </div>
  </>;
}

function Limits({snapshot, error, busy}) {
  const history = snapshot?.items || [];
  const rows = history[history.length - 1]?.rows || [];
  return <section className={styles.limits}>
    <div className={styles.limitHeader}>
      <strong>Codex usage limits</strong>
      <span className={styles.date}>{snapshot?.stamp && "Last updated " + formatDate(snapshot.stamp)}</span>
    </div>
    {error && <div role="alert">{error}</div>}
    {!busy && !error && !rows.length && <div className={styles.date}>Click Refresh to load usage limits and sessions.</div>}
    {rows.map(row => {
      const remaining = Math.round((100 - row.used_percent) * 100) / 100;
      const points = history.flatMap(sample => sample.rows
        .filter(item => item.bucket === row.bucket && item.duration_minutes === row.duration_minutes &&
          (row.duration_minutes || item.window === row.window))
        .map(item => ({t:Date.parse(sample.at),used:item.used_percent,reset:item.resets_at})));
      return <div key={row.bucket + "/" + row.window}>
        <div className={styles.window}>
          <strong>{row.bucket !== "codex" && row.bucket + " · "}{period(row)}</strong>
          <strong>{remaining}% remaining</strong>
          <span className={styles.date}>{row.resets_at ? "Codex reset · " + formatDate(row.resets_at * 1000) : "Reset time unknown"}</span>
        </div>
        {row.duration_minutes === 10080 && <WeeklyChart points={points} reset={row.resets_at * 1000}/>}
      </div>;
    })}
  </section>;
}

function readRoute() {
  const match = /[?&]session=([a-f0-9-]{36})(?:&|$)/.exec(window.location.search);
  return {id:match?.[1]};
}

function App() {
  const [route, setRoute] = useState(readRoute);
  useEffect(() => {
    const pop = () => setRoute(readRoute());
    window.addEventListener("popstate", pop);
    return () => window.removeEventListener("popstate", pop);
  }, []);
  function navigate(id) {
    window.history.pushState(null, "", window.location.pathname + (id ? "?session=" + encodeURIComponent(id) : ""));
    setRoute({id});
  }

  const [request, setRequest] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState("");
  const sessions = useSnapshot(request, sessionsQuery, "codex__history__sessions",
    "Could not refresh sessions. Check access to the local Codex database.");
  const limits = useSnapshot(request, limitsQuery, "codex__history__limits",
    "Could not refresh limits. Check that source-codex is installed and you are signed in to Codex.");
  const {snapshot, error} = sessions;
  const busy = submitting || sessions.busy || limits.busy;

  async function refresh() {
    if (busy) return;
    setSubmitting(true);
    setSubmitError("");
    try {
      const response = await fetch("/api/forms", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({type: "codex_refresh", feed: "sync"}),
      });
      if (!response.ok) throw Error();
      const {uuid} = await response.json();
      if (!uuid) throw Error();
      setRequest(uuid);
    } catch {
      setSubmitError("Could not send the request. Please try again.");
    } finally {setSubmitting(false);}
  }

  const selected = snapshot?.items.find(s => s.id === route.id);
  return <main>
    {route.id && <Detail key={route.id} session={selected} loading={sessions.busy}
      back={() => navigate(null)} date={formatDate}/>}
    <div className={route.id ? styles.hidden : ""}>
    <header>
      <div><small>CODEX / LOCAL HISTORY</small><h1>Sessions</h1></div>
      <div className={styles.actions}>
        {snapshot?.stamp && <span>Last updated {formatDate(snapshot.stamp)}</span>}
        <button className={styles.refresh} onClick={refresh}>{busy ? "Refreshing…" : "Refresh"}</button>
      </div>
    </header>
    <div className={styles.help}>Refresh saves conversations and activity locally for readers of this resource.</div>
    {submitError && <p role="alert">{submitError}</p>}
    <Limits {...limits}/>
    {error && <p role="alert">{error}</p>}
    {snapshot?.items.length ? <Catalog items={snapshot.items} open={navigate}/> :
      !error && <p>{busy ? "Loading…" : "Click Refresh to load local Codex sessions."}</p>}
    </div>
  </main>;
}

createRoot(document.body).render(<App/>);
