import {useEffect, useRef, useState} from "react";
import {createRoot} from "react-dom/client";
import frontPageQuery from "../graphql/front-page.graphql";
import "./news.css";

const months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(" ");
const pad = n => String(n).padStart(2, "0");

function dateLabel(value, dateOnly = false) {
  const date = new Date(value);
  if (!value || !Number.isFinite(date.getTime())) return "—";
  const now = new Date();
  const day = date.getDate() + " " + months[date.getMonth()];
  const year = date.getFullYear() === now.getFullYear() ? "" : " " + date.getFullYear();
  if (dateOnly) return day + year;
  const time = pad(date.getHours()) + ":" + pad(date.getMinutes());
  return date.toDateString() === now.toDateString() ? time : day + year + " · " + time;
}

function DailyChart({rows: stories}) {
  const counts = new Map();
  for (const {published_at} of stories) {
    const date = new Date(published_at);
    if (!published_at || !Number.isFinite(date.getTime())) continue;
    const day = date.setHours(0, 0, 0, 0);
    counts.set(day, (counts.get(day) || 0) + 1);
  }
  if (!counts.size) return null;
  const rows = [...counts.keys()].sort((a, b) => a - b).map(day => ({day, news_count: counts.get(day)}));
  const width = Math.max(850, rows.length * 82);
  const step = (width - 54) / rows.length;
  const max = Math.max(1, ...rows.map(r => +r.news_count));
  const unit = 10 ** Math.floor(Math.log10(max / 4));
  const tick = Math.ceil(max / 4 / unit) * unit;
  return <div className="scroll">
    <svg viewBox={`0 0 ${width} 236`} width={width} height="236" role="img" aria-label="Story counts by publication date">
      {[0, 1, 2, 3, 4].map(n => {
        const y = 201 - n * 43;
        return <g key={n}>
          <line x1="44" x2={width - 10} y1={y} y2={y} stroke="#e8e9ed"/>
          <text x="34" y={y + 4} textAnchor="end">{n * tick}</text>
        </g>;
      })}
      {rows.map(({day, news_count}, index) => {
        const x = 44 + step * (index + 0.5);
        const height = 172 * news_count / (4 * tick);
        const bar = Math.min(68, step * 0.65);
        return <g key={day} className="day">
          <title>{dateLabel(day, true)} · {news_count} stories</title>
          <rect x={x - bar/2} y={201-height} rx="4" width={bar} height={height}/>
          <text className="total" x={x} y={193-height} textAnchor="middle">{news_count}</text>
          <text x={x} y="224" textAnchor="middle">{dateLabel(day, true)}</text>
        </g>;
      })}
    </svg>
  </div>;
}

function storyHref(story) {
  if (story.url) {
    try {
      const url = new URL(story.url);
      if (["https:", "http:"].includes(url.protocol) && !url.username && !url.password && url.href.length <= 16384) {
        return url.href;
      }
    } catch {
      // A malformed source URL still has a discussion on Hacker News.
    }
  }
  return "https://news.ycombinator.com/item?id=" + encodeURIComponent(story.id);
}

function Stories({refreshing, rows, pending, onMark, needsRead}) {
  return <div className="scroll">
    <table>
      <thead><tr><th>Title</th><th>Author</th><th>Score</th><th>Published</th><th>Loaded ↓</th><th>Status</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.id} className={row.is_read ? "readStory" : row.is_new ? "newStory" : undefined}>
        <td>
          {!row.is_read && !!row.is_new && <span className="newBadge">NEW</span>}
          <a className="storyTitle" href={storyHref(row)}>{row.title}</a>
        </td>
        <td>{row.author || "—"}</td>
        <td className="score">{row.score ?? "—"}</td>
        <td>{dateLabel(row.published_at)}</td>
        <td>{dateLabel(row.loaded_at)}</td>
        <td>
          {refreshing ? "Refreshing…" : <button type="button" className="mark" onClick={() => onMark(row)}
            aria-label={(row.is_read ? "Mark as unread: " : "Mark as read: ") + row.title}
            title={row.is_read ? "Mark as unread" : "Mark as read"}>
            {pending.has(row.id) ? "Saving…" : needsRead ? "Refresh the feed" : row.is_read ? "✓ Read" : "Mark as read"}
          </button>}
        </td>
      </tr>)}</tbody>
    </table>
  </div>;
}

function FrontPage() {
  const [feed, setFeed] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [page, setPage] = useState(0);
  const [revision, setRevision] = useState(0);
  const [pending, setPending] = useState(new Set());
  const queued = useRef([]);
  const outstanding = useRef(new Set());
  const saving = useRef(false);
  const [needsRead, setNeedsRead] = useState(false);

  function mark(row) {
    if ((!saving.current && (busy || needsRead)) || outstanding.current.has(row.id)) return;
    outstanding.current.add(row.id);
    setPending(new Set(outstanding.current));
    queued.current.push({type: "story_read_event", id: row.id, is_read: row.is_read ? 0 : 1});
    if (saving.current) return;
    saving.current = true;
    setError("");
    drain();
  }

  function finish() {
    outstanding.current.clear();
    saving.current = false;
    setPending(new Set());
    setBusy(false);
  }

  async function drain() {
    let saved = false;
    while (queued.current.length) {
      const event = queued.current.shift();
      let rejected = false;
      try {
        const response = await fetch("/api/forms", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(event),
        });
        if (!response.ok) {
          rejected = response.status >= 400 && response.status < 500;
          throw Error("HTTP " + response.status);
        }
        saved = true;
      } catch (e) {
        if (!rejected) setNeedsRead(true);
        const reason = rejected ? "Could not save the change." : "Could not confirm the change. Refresh the feed.";
        setError(previous => [previous, event.id + " — " + reason + " " + e.message].filter(Boolean).join(" "));
      }
    }
    if (saved) {
      setNeedsRead(true);
      setBusy(true);
      setRevision(n => n + 1);
    } else {
      finish();
    }
  }

  useEffect(() => {
    let active = true;
    const afterSave = saving.current;
    async function read() {
      try {
        const response = await fetch("/graphql", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({query: frontPageQuery}),
        });
        if (!response.ok) throw Error("Hacker News HTTP " + response.status);
        const {data, errors} = await response.json();
        const rows = data?.hacker_news__hackernews__front_page;
        if (errors?.length || !Array.isArray(rows)) {
          const message = errors?.[0]?.message;
          throw Error(message && message !== "internal error" ? message :
            "Could not load the feed. If you see Connect algolia above, set up the connection. Otherwise, select Refresh.");
        }
        const ids = new Set();
        for (const row of rows) {
          if (!row?.id || ![0, 1].includes(row.is_read) || !row.title || !Number.isFinite(Date.parse(row.created_at)) || ids.has(row.id)) {
            throw Error("Invalid Hacker News story");
          }
          ids.add(row.id);
        }
        if (!active) return;
        const now = new Date().toISOString();
        setFeed(previous => {
          const prior = new Map(previous?.stories.map(story => [story.id, story]));
          const stories = rows.map(row => {
            const seen = prior.get(row.id);
            return {
              ...row, score: row.points, published_at: row.created_at,
              loaded_at: seen?.loaded_at ?? now, is_new: seen && afterSave ? seen.is_new : !!previous && !seen,
              arrival: seen?.arrival ?? revision,
            };
          });
          stories.sort((a, b) => b.arrival - a.arrival || Date.parse(b.published_at) - Date.parse(a.published_at));
          return {stories, refreshed_at: now};
        });
        setPage(p => afterSave ? Math.min(p, Math.max(0, Math.ceil(rows.length / 10) - 1)) : 0);
        setNeedsRead(false);
      } catch (e) {
        if (active) setError(previous => [previous, (afterSave ? "Saved. Refresh the feed to check the change. " : "") + e.message].filter(Boolean).join(" "));
      } finally {
        if (active) {
          // A different story can be queued while GraphQL is still fetching the live feed.
          if (queued.current.length) drain();
          else finish();
        }
      }
    }
    read();
    return () => {active = false;};
  }, [revision]);

  function refresh() {
    if (busy || saving.current) return;
    setBusy(true);
    setError("");
    setRevision(n => n + 1);
  }

  const stories = feed?.stories || [];
  const pages = Math.ceil(stories.length / 10);
  return <>
    <section>
      <div className="feedHead">
        <div>
          <h2>Front page</h2>
          <p>Live · Algolia{feed?.refreshed_at && " · " + dateLabel(feed.refreshed_at)}</p>
        </div>
        <button className="sync" disabled={busy || pending.size > 0} onClick={refresh}>{busy || pending.size > 0 ? "Refreshing…" : "Refresh"}</button>
      </div>
      {error && <p role="alert">{error}</p>}
      {stories.length > 0 ? <Stories refreshing={busy && !saving.current} needsRead={needsRead && !busy} pending={pending} onMark={mark} rows={stories.slice(page * 10, page * 10 + 10)}/> :
        !busy && !error && <p>No front-page stories.</p>}
      {pages > 1 && <div className="pager">
        <button disabled={!page} onClick={() => page > 0 && setPage(page - 1)}>Previous</button>
        <span>{page + 1} / {pages}</span>
        <button disabled={page + 1 >= pages} onClick={() => page + 1 < pages && setPage(page + 1)}>Next</button>
      </div>}
    </section>
    {stories.length > 0 && <section>
      <h2>Stories by day</h2>
      <DailyChart rows={stories}/>
    </section>}
  </>;
}

function App() {
  return <main>
    <header>
      <h1><span>Y</span> Hacker News</h1>
    </header>
    <FrontPage/>
  </main>;
}
const path = window.resourcePath;
createRoot(document.body).render(
  path === "/" ? <App/> : <p role="alert">Route not found: {path}</p>
);
