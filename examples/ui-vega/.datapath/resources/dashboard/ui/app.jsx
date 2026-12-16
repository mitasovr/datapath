import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import dailyQuery from "../graphql/news-by-day.graphql";
import recentQuery from "../graphql/recent-news.graphql";
import "./news.css";

function useRows(query, field, variables, revision) {
  const [result, setResult] = useState({loading: true});
  useEffect(() => {
    let active = true;
    setResult({loading: true});
    async function load() {
      const response = await fetch("/graphql", {
        method: "POST",
        headers: {"Content-Type": "application/json"},
        body: JSON.stringify({query, variables}),
      });
      if (!response.ok) throw Error("HTTP " + response.status);
      const {data, errors} = await response.json();
      if (errors?.length || !Array.isArray(data?.[field])) {
        throw Error(errors?.[0]?.message || "Unexpected response");
      }
      if (active) setResult({rows: data[field]});
    }
    load().catch(error => {
      if (active) setResult({error: error.message});
    });
    return () => {active = false};
  }, [query, field, revision, variables]);
  return result;
}

function dateLabel(value, time = false) {
  const date = new Date(value);
  if (!value || !Number.isFinite(date.getTime())) return "—";
  const stamp = date.toUTCString();
  return stamp.slice(5, 11) + (time ? " · " + stamp.slice(17, 22) : "");
}

function DailyChart({rows}) {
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
          <title>{day} · {news_count} stories</title>
          <rect x={x - bar/2} y={201-height} rx="4" width={bar} height={height}/>
          <text className="total" x={x} y={193-height} textAnchor="middle">{news_count}</text>
          <text x={x} y="224" textAnchor="middle">{dateLabel(day)}</text>
        </g>;
      })}
    </svg>
  </div>;
}

function StoryAddress({story}) {
  const [open, setOpen] = useState(false);
  let address = "https://news.ycombinator.com/item?id=" + story.id;
  let domain = "news.ycombinator.com";
  if (story.url) {
    try {
      const url = new URL(story.url);
      if (url.protocol === "https:" || url.protocol === "http:") {
        domain = url.hostname.replace(/^www[.]/, "");
        address = story.url;
      }
    } catch {
      // A malformed source URL still has a discussion on Hacker News.
    }
  }
  return <div>
    <button className="domain" onClick={() => setOpen(value => !value)}
      title={open ? "Hide URL" : "Show URL for copying"}>
      {domain} {open ? "▴" : "▾"}
    </button>
    <div>{open && <code>{address}</code>}</div>
  </div>;
}

function Stories({rows}) {
  return <div className="scroll">
    <table>
      <thead><tr><th>Title</th><th>Author</th><th>Score</th><th>Published · UTC</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.id}>
        <td><strong>{row.title}</strong><StoryAddress story={row}/></td>
        <td>{row.author || "—"}</td>
        <td className="score">{row.score ?? "—"}</td>
        <td>{dateLabel(row.published_at, true)}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

function Panel({title, result, children: Body}) {
  return <section>
    <h2>{title}</h2>
    <div>{result.loading ? <p>Loading…</p> :
      result.error ? <p role="alert">Could not load data. {result.error}</p> :
      !result.rows.length ? <p>No stories available.</p> : <Body rows={result.rows}/>}</div>
  </section>;
}

const limit = {limit: 10};

function App() {
  const [revision, setRevision] = useState(0);
  const daily = useRows(dailyQuery, "dashboard__hackernews__hackernews_news_by_day", undefined, revision);
  const recent = useRows(recentQuery, "dashboard__hackernews__hackernews_top", limit, revision);
  return <main>
    <header>
      <h1><span>Y</span> Hacker News</h1>
      <button onClick={() => setRevision(n => n + 1)}>Refresh</button>
    </header>
    <Panel title="Stories by day" result={daily}>{DailyChart}</Panel>
    <Panel title="Latest stories" result={recent}>{Stories}</Panel>
  </main>;
}
createRoot(document.body).render(<App/>);
