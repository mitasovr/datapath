import query from "../graphql/rates.graphql";
import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import styles from "./plan.module.css";

const barCount = 6;

function SeatChart({ seats, rate, annual, onSelect }) {
  const max = Math.max(seats, barCount);
  const title = annual ? "Annual cost by team size" : "Monthly cost by team size";
  return (
    <div className={styles.chart}>
      <h2>{title}</h2>
      <svg viewBox="0 0 360 148" role="img" aria-label={title}>
        {Array.from({ length: barCount }, (_, i) => {
          const count = max - barCount + i + 1;
          const selected = count === seats;
          const x = (i + 0.5) * 360 / barCount;
          const height = 96 * count / max;
          return (
            <g key={i} onClick={() => onSelect(count)}>
              <rect x={x - 20} y={120 - height} width={40} height={height}
                fill={selected ? "#08736b" : "#c2e2da"} />
              <text x={x} y={112 - height} textAnchor="middle">{`$${rate * count}`}</text>
              <text x={x} y="140" textAnchor="middle" fill={selected ? "#08736b" : "#536b65"}>{count}</text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

function Plan() {
  const latest = useRef({ period: "monthly", seats: 3 });
  const queue = useRef(Promise.resolve());
  const [selection, setSelection] = useState(latest.current);
  const [status, setStatus] = useState("");
  const [rates, setRates] = useState(null);
  const [error, setError] = useState("");
  useEffect(() => {
    async function load() {
      const response = await fetch("/graphql", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query }),
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const { data, errors } = await response.json();
      const monthly = data?.rates?.find(row => row.period === "monthly");
      const yearly = data?.rates?.find(row => row.period === "yearly");
      if (errors?.length || !monthly || !yearly) throw new Error("Missing rates");
      if (data.selection.length) {
        latest.current = data.selection[0];
        setSelection(latest.current);
        setStatus("Saved");
      }
      setRates({ monthly, yearly });
    }
    load().catch(e => setError(e.message));
  }, []);
  if (error) return <p>Cannot load prices: {error}</p>;
  if (!rates) return <p>Loading prices…</p>;
  const { period, seats } = selection;
  const annual = period === "yearly";

  function save(next) {
    latest.current = next;
    setSelection(next);
    setStatus("Saving…");
    // Serialize writes so a slow request cannot overwrite a more recent choice.
    queue.current = queue.current.then(async () => {
      const response = await fetch("/api/forms", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ type: "react_demo_selection", ...next }),
      });
      if (!response.ok) throw new Error();
      if (latest.current === next) setStatus("Saved");
    }).catch(() => {
      if (latest.current === next) setStatus("Could not save");
    });
  }

  function choose(changes) {
    const current = latest.current;
    const next = { ...current, ...changes };
    if (next.period !== current.period || next.seats !== current.seats) save(next);
  }

  const rate = (annual ? rates.yearly : rates.monthly).price;
  const savings = Math.round(100 * (1 - rates.yearly.price / (12 * rates.monthly.price)));
  return (
    <article className={styles.card}>
      <header className={styles.header}>
        <span className={styles.mark}>W</span>
        <h1>Workspace Pro</h1>
      </header>
      <div className={styles.period}>
        <button className={annual ? "" : styles.active}
          onClick={() => choose({ period: "monthly" })}>{rates.monthly.label}</button>
        <button className={annual ? styles.active : ""}
          onClick={() => choose({ period: "yearly" })}>{rates.yearly.label} · Save {savings}%</button>
      </div>
      <div className={styles.row}>
        <div>Team seats<p>{`$${rate} per seat / ${annual ? "year" : "month"}`}</p></div>
        <div className={styles.stepper}>
          <button aria-label="Remove seat"
            onClick={() => choose({ seats: Math.max(1, latest.current.seats - 1) })}>−</button>
          <span>{seats}</span>
          <button aria-label="Add seat"
            onClick={() => choose({ seats: latest.current.seats + 1 })}>+</button>
        </div>
      </div>
      <SeatChart seats={seats} rate={rate} annual={annual} onSelect={count => choose({ seats: count })} />
      <div className={styles.total}>
        <span>{annual ? "Annual total" : "Monthly total"}</span>
        <strong>{`$${seats * rate}`}</strong>
      </div>
      <div className={styles.save} role="status">
        <span>{status}</span>
        <button onClick={() => save(selection)}>{status === "Could not save" ? "Retry" : ""}</button>
      </div>
    </article>
  );
}

const root = createRoot(document.body);
root.render(<Plan />);
