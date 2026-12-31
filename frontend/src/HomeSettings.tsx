import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api, sentence } from "./api";

const KINDS: Record<string, string> = {
  light: "Lights", switch: "Switches", fan: "Fans", input_boolean: "Toggles", climate: "Thermostats",
  scene: "Scenes", script: "Scripts", lock: "Locks (status only)", cover: "Garage doors and blinds (status only)",
  alarm_control_panel: "Alarms (status only)", binary_sensor: "Doors, windows and motion", sensor: "Sensors",
  person: "People", weather: "Weather", media_player: "Media players (status only)",
  vacuum: "Vacuums (status only)", water_heater: "Water heaters (status only)",
};

interface Choice { id: string; name: string; status: string }

export function HomeConnect({ onConnected }: { onConnected: () => void }) {
  const [url, setUrl] = useState("");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("POST", "/api/home/connection", { url: url.trim(), token: token.trim() });
      onConnected();
    } catch (problem) {
      setError(sentence(problem));
      setBusy(false);
    }
  }
  return (
    <div className="add">
      <form onSubmit={submit}>
        <ol>
          <li>In Home Assistant, add a separate user for CalAgg that is not an administrator, and sign in as it.</li>
          <li>Open that user's profile, then Security, and create a long-lived access token.</li>
          <li>Paste it here. It stays on the CalAgg server.</li>
        </ol>
        <label>
          Home Assistant address
          <input type="url" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="http://192.168.1.50:8123" required />
        </label>
        <label>
          Access token
          <input type="password" value={token} onChange={(e) => setToken(e.target.value)} required autoComplete="off" />
        </label>
        {error && <p className="notice" role="alert">{error}</p>}
        <button className="primary" disabled={busy}>{busy ? "Connecting…" : "Connect"}</button>
      </form>
    </div>
  );
}

export function HomeTiles({ tiles, names, onChange, onRename }: {
  tiles: string[]; names: Record<string, string>;
  onChange: (tiles: string[]) => void; onRename: (id: string, name: string) => void;
}) {
  const [choices, setChoices] = useState<Choice[] | null>(null);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    api<{ choices: Choice[] }>("GET", "/api/home/choices")
      .then((answer) => setChoices(answer.choices))
      .catch((problem) => setError(sentence(problem)));
  }, []);
  const nameOf = (id: string) => choices?.find((c) => c.id === id)?.name ?? id;
  const move = (index: number) => {
    const next = [...tiles];
    [next[index - 1], next[index]] = [next[index], next[index - 1]];
    onChange(next);
  };
  const words = search.toLowerCase().split(/\s+/).filter(Boolean);
  const shown = choices?.filter((c) => words.every((w) => `${c.name} ${c.id}`.toLowerCase().includes(w))) ?? [];
  return (
    <>
      {tiles.length > 0 && (
        <ul>
          {tiles.map((id, i) => (
            <li key={id} className="row">
              <input
                aria-label={`Name for ${nameOf(id)}`}
                value={names[id] ?? ""}
                placeholder={nameOf(id)}
                maxLength={80}
                onChange={(e) => onRename(id, e.target.value)}
              />
              <span className="source">{KINDS[id.split(".")[0]] ?? ""}</span>
              {i > 0 && <button type="button" className="quiet" aria-label={`Move ${nameOf(id)} up`} onClick={() => move(i)}>Move up</button>}
              <button type="button" className="quiet" aria-label={`Remove ${nameOf(id)}`} onClick={() => onChange(tiles.filter((t) => t !== id))}>Remove</button>
            </li>
          ))}
        </ul>
      )}
      <h4>Choose devices for the Home tab</h4>
      {error && <p className="notice" role="alert">{error}</p>}
      {!error && !choices && <p>Loading devices…</p>}
      {choices && (
        <div className="add devices">
          <input type="search" aria-label="Search devices" placeholder="Search devices" value={search} onChange={(e) => setSearch(e.target.value)} />
          <div className="device-list">
            {Object.entries(KINDS).map(([kind, title]) => {
              const group = shown.filter((c) => c.id.startsWith(`${kind}.`));
              return group.length > 0 && (
                <fieldset key={kind}>
                  <legend>{title}</legend>
                  {group.map((c) => (
                    <label key={c.id} className="check" title={c.id}>
                      <input
                        type="checkbox"
                        checked={tiles.includes(c.id)}
                        onChange={(e) => onChange(e.target.checked ? [...tiles, c.id] : tiles.filter((t) => t !== c.id))}
                      />
                      {c.name} <span className="source">{c.status}</span>
                    </label>
                  ))}
                </fieldset>
              );
            })}
            {shown.length === 0 && <p>No matching devices.</p>}
          </div>
        </div>
      )}
    </>
  );
}
