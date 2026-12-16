import {createRoot} from "react-dom/client";
import "./catalog.css";

const resources = [
  { label: "Hacker News", prefix: "hacker-news" },
  { label: "Incoming Files", prefix: "incoming-files" },
  { label: "Inventory", prefix: "inventory" },
  { label: "Main", prefix: "main" },
  { label: "Personal Budget", prefix: "personal-budget" },
  { label: "React Demo", prefix: "react-demo" },
  { label: "Table Browser", prefix: "tables" },
  { label: "Task Tracker", prefix: "tasktracker" },
  { label: "Tic Tac Toe", prefix: "tic-tac-toe" },
  { label: "Uploader", prefix: "uploader" },
];

function Catalog() {
  const current = window.location.pathname.split("/")[1];
  return <main>
    <header>
      <span className="brand">DATAPATH</span>
      <span>{resources.length} resources</span>
    </header>
    <h1>Resources</h1>
    <nav aria-label="Resources">
      {resources.map(({label, prefix}) => (
        <a key={prefix} href={"/" + prefix}>
          <span className="mark">{label.slice(0, 2).toUpperCase()}</span>
          <strong>{label}</strong>
          <code>/{prefix}</code>
          {prefix === current ? <small>Current</small> : <span className="indicator" />}
        </a>
      ))}
    </nav>
    <p>Paths without an active link can be copied into the browser address bar.</p>
  </main>;
}

createRoot(document.body).render(<Catalog/>);
