import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import query from "../graphql/board.graphql";
import s from "./game.module.css";

const positions = Array.from("123456789");
const lines = ["012","345","678","036","147","258","048","246"];

function Mark({ player }) {
  return <svg className={player ? s[player] : s.hidden} viewBox="0 0 64 64" fill="none" stroke="currentColor"
    strokeWidth="9" strokeLinecap="round" aria-hidden="true">
    <path d="M12 12L52 52M52 12L12 52"/>
    <circle cx="32" cy="32" r="23"/>
  </svg>;
}

async function post(url, payload) {
  const response = await fetch(url, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw new Error(response.status === 422
    ? "Ход отклонён. Проверьте текущее поле."
    : "Не удалось связаться с игрой.");
  return response;
}

function Game() {
  const [cells, setCells] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const pending = useRef(false);

  async function update(cell) {
    if (pending.current || (cell && error)) return;
    pending.current = true;
    setBusy(true);
    setError("");
    try {
      if (cell) await post("/api/forms", {
        type: "tic_tac_toe_move", previous: cells[0].version, cell,
      });
      const response = await post("/graphql", { query });
      const { data, errors } = await response.json();
      const rows = data?.tic_tac_toe__game__board;
      if (errors?.length || rows?.length !== 9) throw new Error("Поле недоступно.");
      setCells([...rows].sort((a,b) => a.cell - b.cell));
    } catch (reason) {
      setError(reason.message || "Не удалось получить состояние игры.");
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }
  useEffect(() => { void update(); }, []);

  const status = cells[0]?.status || "Загрузка…";
  const player = status.endsWith("X") ? "X" : status.endsWith("O") ? "O" : "";
  const won = lines.filter(line => player && [...line].every(i => cells[i]?.symbol === player)).join("");
  const moves = cells.filter(c => c.symbol !== "·").length;
  return <main className={s.page} lang="ru">
    <section className={s.game}>
      <h1>Крестики-нолики</h1>
      <div className={s.info}>
        <strong role="status" className={player ? s[player] : ""}>
          <Mark player={player}/><span>{status}</span>
        </strong>
        <span>Ходы <b>{`${moves} / 9`}</b></span>
      </div>
      <div className={s.grid} role="group" aria-label="Игровое поле">
        {positions.map((cell, i) => {
          const { symbol = "·", available } = cells[i] || {};
          const win = won.includes(String(i));
          const free = available === "yes" && !busy && !error;
          const mark = symbol === "·" ? "" : symbol;
          return <button key={cell}
            aria-label={`Клетка ${cell}, ${mark || "пусто"}${win ? ", Выигрыш" : ""}`}
            className={[s.cell, s[mark || player], free && s.free, !mark && s.empty, win && s.win].filter(Boolean).join(" ")}
            onClick={() => { if (free) void update(cell); }}>
            <Mark player={mark || player}/>
          </button>;
        })}
      </div>
      <p role="alert">{error}</p>
      <button className={s.reset} onClick={() => { if (!busy && (cells.length || error)) void update(error ? undefined : "0"); }}>
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
          strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M3 4v6h6M3.5 10a8.5 8.5 0 1 1 2 8"/>
        </svg>
        <span>{error ? "Обновить поле" : "Начать заново"}</span>
      </button>
    </section>
  </main>;
}

createRoot(document.body).render(<Game/>);
