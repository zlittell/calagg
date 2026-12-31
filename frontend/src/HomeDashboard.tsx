import { useEffect, useRef, useState } from "react";
import { api, sentence } from "./api";
import { useIdle } from "./useIdle";

interface Tile {
  id: string;
  name: string;
  status: string;
  alert: boolean;
  on: boolean;
  action: "toggle" | "run" | "temperature" | null;
  target: number | null;
}

type Answer = { tiles: Tile[] };

function TileCard({ tile, busy, act }: {
  tile: Tile; busy: boolean; act: (request: { action: string; value?: boolean | number }) => void;
}) {
  const text = (
    <>
      <strong>{tile.name}</strong>
      <span>{busy ? "Working…" : tile.status || (tile.action === "run" ? "Tap to run" : "")}</span>
    </>
  );
  const look = `tile ${tile.on ? "on" : ""} ${tile.alert ? "alert" : ""}`;
  if (tile.action === "toggle") {
    return (
      <button className={look} aria-pressed={tile.on} disabled={busy} onClick={() => act({ action: "toggle", value: !tile.on })}>
        {text}
      </button>
    );
  }
  if (tile.action === "run") {
    return <button className={look} disabled={busy} onClick={() => act({ action: "run" })}>{text}</button>;
  }
  return (
    <div className={look}>
      {text}
      {tile.action === "temperature" && tile.target !== null && (
        <div className="target">
          <button disabled={busy} aria-label={`Lower ${tile.name}`} onClick={() => act({ action: "temperature", value: tile.target! - 1 })}>−</button>
          <b>Set to {tile.target}°</b>
          <button disabled={busy} aria-label={`Raise ${tile.name}`} onClick={() => act({ action: "temperature", value: tile.target! + 1 })}>+</button>
        </div>
      )}
    </div>
  );
}

export function HomeDashboard({ onIdle }: { onIdle: () => void }) {
  const [tiles, setTiles] = useState<Tile[] | null>(null);
  const [busy, setBusy] = useState<string[]>([]);
  const [problem, setProblem] = useState("");
  const [failed, setFailed] = useState("");
  const actions = useRef(0); // so that a slow refresh can't undo a newer tap
  useIdle(true, 5, onIdle);

  useEffect(() => {
    let stopped = false;
    let timer = 0;
    async function load() {
      const before = actions.current;
      try {
        const answer = await api<Answer>("GET", "/api/home/tiles");
        if (stopped) return;
        if (before === actions.current) setTiles(answer.tiles);
        setProblem("");
      } catch (error) {
        if (stopped) return;
        setProblem(sentence(error));
      }
      timer = window.setTimeout(load, 5_000);
    }
    load();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, []);

  async function act(tile: Tile, request: object) {
    actions.current += 1;
    setBusy((ids) => [...ids, tile.id]);
    setFailed("");
    try {
      const answer = await api<Answer>("POST", `/api/home/tiles/${encodeURIComponent(tile.id)}`, request);
      setTiles(answer.tiles);
    } catch (error) {
      setFailed(`${tile.name} didn't change. ${sentence(error)}`);
    }
    actions.current += 1;
    setBusy((ids) => ids.filter((id) => id !== tile.id));
  }

  return (
    <div className="home">
      {(problem || failed) && (
        <p className="notice" role="alert">
          {failed || `${problem}${tiles ? " These may be out of date." : ""}`}
        </p>
      )}
      {!tiles && !problem && <p>Loading…</p>}
      {tiles?.length === 0 && <p>No devices yet. Choose some in Settings, under Home Assistant.</p>}
      <div className="tiles">
        {tiles?.map((t) => <TileCard key={t.id} tile={t} busy={busy.includes(t.id)} act={(r) => act(t, r)} />)}
      </div>
    </div>
  );
}
