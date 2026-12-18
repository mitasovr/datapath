import {useEffect, useState} from "react";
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

function Stories({rows, frontPage = false}) {
  return <div className="scroll">
    <table>
      <thead><tr><th>Title</th><th>Author</th><th>Score</th><th>Published</th>{frontPage && <th>Loaded ↓</th>}</tr></thead>
      <tbody>{rows.map(row => <tr key={row.id} className={row.is_new ? "newStory" : undefined}>
        <td>
          {!!row.is_new && <span className="newBadge">NEW</span>}
          <a className="storyTitle" href={storyHref(row)}>{row.title}</a>
        </td>
        <td>{row.author || "—"}</td>
        <td className="score">{row.score ?? "—"}</td>
        <td>{dateLabel(row.published_at)}</td>
        {frontPage && <td>{dateLabel(row.loaded_at)}</td>}
      </tr>)}</tbody>
    </table>
  </div>;
}

function FrontPage() {
  const [snapshot, setSnapshot] = useState(null);
  const [busy, setBusy] = useState(true);
  const [error, setError] = useState("");
  const [page, setPage] = useState(0);
  const [request, setRequest] = useState(null);

  useEffect(() => {
    let active = true;
    let timer;
    const deadline = Date.now() + 210000;
    async function check() {
      try {
        const response = await fetch("/graphql", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({query: frontPageQuery}),
        });
        const {data, errors} = await response.json();
        const rows = data?.dashboard__hackernews__front_page;
        if (!response.ok || errors?.length || !Array.isArray(rows)) {
          throw Error(errors?.[0]?.message || "Cannot read refresh status");
        }
        if (!active) return;
        const row = rows[0];
        if (row) {
          const stories = JSON.parse(row.stories).map(story => ({
            ...story, id: story.objectID, score: story.points, published_at: story.created_at,
          }));
          setSnapshot({...row, stories});
        }
        if (row?.status === "pending" || (request && !row)) {
          if (Date.now() > deadline) throw Error("Refresh is taking longer than expected. Reload to check.");
          timer = setTimeout(check, 2000);
          return;
        }
        if (row?.status === "failed") setError("Airbyte refresh failed. Try again.");
        setBusy(false);
      } catch (e) {
        if (active) {
          setBusy(false);
          setError(e.message);
        }
      }
    }
    check();
    return () => {active = false; clearTimeout(timer);};
  }, [request]);

  async function refresh() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/forms", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({type: "dashboard_refresh", feed: "front_page"}),
      });
      const result = await response.json();
      if (!response.ok || !result.uuid) throw Error(result.message || "Refresh request failed");
      setPage(0);
      setRequest(result.uuid);
    } catch (e) {
      setBusy(false);
      setError(e.message);
    }
  }

  const stories = snapshot?.stories || [];
  const pages = Math.ceil(stories.length / 10);
  return <>
    <section>
      <div className="feedHead">
        <div>
          <h2>Front page</h2>
          <p>Airbyte · Algolia{snapshot?.refreshed_at && " · " + dateLabel(snapshot.refreshed_at)}</p>
        </div>
        <button className="sync" disabled={busy} onClick={refresh}>{busy ? "Обновление…" : "Обновить"}</button>
      </div>
      {error && <p role="alert">{error}</p>}
      {stories.length > 0 ? <Stories frontPage rows={stories.slice(page * 10, page * 10 + 10)}/> :
        !busy && !error && <p>Click «Обновить» to load the Hacker News front page.</p>}
      {pages > 1 && <div className="pager">
        <button disabled={!page} onClick={() => setPage(page - 1)}>Previous</button>
        <span>{page + 1} / {pages}</span>
        <button disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</button>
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
createRoot(document.body).render(<App/>);
