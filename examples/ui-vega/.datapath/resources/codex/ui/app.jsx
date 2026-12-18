import {useEffect, useState} from "react";
import {createRoot} from "react-dom/client";
import query from "../graphql/sessions.graphql";
import styles from "./sessions.module.css";

const size = 12;
const months = "янв фев мар апр май июн июл авг сен окт ноя дек".split(" ");
const pad = n => String(n).padStart(2, "0");
function formatDate(value) {
  const d = new Date(value);
  if (!Number.isFinite(d.getTime())) return "—";
  return d.getDate() + " " + months[d.getMonth()] + " " + d.getFullYear() +
    " · " + pad(d.getHours()) + ":" + pad(d.getMinutes());
}

function Catalog({items}) {
  const [archived, setArchived] = useState(false);
  const [project, setProject] = useState(null);
  const [page, setPage] = useState(0);
  const [expanded, setExpanded] = useState(null);
  const archivedCount = items.filter(s => s.archived).length;
  const rows = items.filter(s => !!s.archived === archived && (!project || s.project === project))
    .sort((a, b) => b.updated_at - a.updated_at || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0));
  const pages = Math.ceil(rows.length / size);
  const index = Math.max(0, Math.min(page, pages - 1));
  function reset() {
    setExpanded(null);
    setPage(0);
  }
  return <section>
    <div className={styles.filters}>
      {[false, true].map(flag => <button key={String(flag)}
        className={flag === archived ? styles.selected : ""}
        onClick={() => {setArchived(flag); setProject(null); reset();}}>
        {flag ? "Архив" : "Активные"} <b>{flag ? archivedCount : items.length - archivedCount}</b>
      </button>)}
      {project && <button onClick={() => {setProject(null); reset();}}>{project} ×</button>}
    </div>
    {!rows.length ? <p>Нет сессий в этой группе.</p> : <>
      <div className={styles.labels}><span>Сессия</span><span>Проект</span><span>Обновлено ↓</span></div>
      {rows.slice(index * size, (index + 1) * size).map(s =>
        <article key={s.id}>
          <div className={styles.row}>
            <button className={styles.name} onClick={() => setExpanded(expanded === s.id ? null : s.id)}>
              {s.name || "Сессия " + s.id.slice(-8)}
            </button>
            <div>{s.project ? <button className={styles.project} title="Показать сессии проекта"
              onClick={() => {setProject(s.project); reset();}}>{s.project}</button> : "—"}</div>
            <span className={styles.date}>{s.updated_at ? formatDate(s.updated_at) : "—"}</span>
          </div>
          {expanded === s.id && <div className={styles.info}>
            <code>{s.id}</code>{s.created_at && <span>Создана {formatDate(s.created_at)}</span>}
          </div>}
        </article>)}
      <footer>
        <span>{index * size + 1}–{Math.min(rows.length, (index + 1) * size)} из {rows.length}</span>
        <button className={!index ? styles.muted : ""} onClick={() => index > 0 && setPage(index - 1)}>Назад</button>
        <button className={index + 1 >= pages ? styles.muted : ""} onClick={() => index + 1 < pages && setPage(index + 1)}>Далее</button>
      </footer>
    </>}
  </section>;
}

function App() {
  const [snapshot, setSnapshot] = useState(null);
  const [error, setError] = useState("");
  const [request, setRequest] = useState(null);
  const [busy, setBusy] = useState(true);

  useEffect(() => {
    let active = true;
    let timer;
    const deadline = Date.now() + 210000;
    async function load() {
      try {
        const response = await fetch("/graphql", {
          method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify({query}),
        });
        if (!response.ok) throw Error("Не удалось загрузить список");
        const {data, errors} = await response.json();
        const rows = data?.codex__history__sessions;
        if (errors?.length || !Array.isArray(rows)) throw Error("Не удалось загрузить список");
        if (!active) return;
        const row = rows[0];
        if (row?.status === "pending" || (request && !row)) {
          if (Date.now() > deadline) throw Error("Обновление затянулось. Перезагрузите страницу для проверки.");
          if (row) setSnapshot(old => old || {items: JSON.parse(row.items), stamp: row.refreshed_at});
          timer = setTimeout(load, 1500);
          return;
        }
        setSnapshot({items: JSON.parse(row?.items || "[]"), stamp: row?.refreshed_at});
        if (row?.status === "failed") setError("Сессии не обновлены. Проверьте доступ к локальной базе Codex.");
        setBusy(false);
      } catch (e) {
        if (active) {setError(e.message); setBusy(false);}
      }
    }
    load();
    return () => {active = false; clearTimeout(timer);};
  }, [request]);

  async function refresh() {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      const response = await fetch("/api/forms", {
        method: "POST", headers: {"Content-Type": "application/json"},
        body: JSON.stringify({type: "codex_refresh", feed: "sessions"}),
      });
      if (!response.ok) throw Error();
      const {uuid} = await response.json();
      if (!uuid) throw Error();
      setRequest(uuid);
    } catch {
      setError("Не удалось отправить запрос. Попробуйте ещё раз.");
      setBusy(false);
    }
  }

  return <main>
    <header>
      <div><small>CODEX / ЛОКАЛЬНАЯ ИСТОРИЯ</small><h1>Сессии</h1></div>
      <div className={styles.actions}>
        {snapshot?.stamp && <span>Снимок от {formatDate(snapshot.stamp)}</span>}
        <button className={styles.refresh} onClick={refresh}>{busy ? "Обновление…" : "Обновить"}</button>
      </div>
    </header>
    {error && <p role="alert">{error}</p>}
    {snapshot?.items.length ? <Catalog items={snapshot.items}/> :
      !error && <p>{busy ? "Загрузка…" : "Нажмите «Обновить», чтобы загрузить сессии из локального Codex."}</p>}
  </main>;
}

createRoot(document.body).render(<App/>);
