import { useCallback, useEffect, useState } from "react";
import type { FormEvent, ReactNode } from "react";
import { api, sentence } from "./api";
import { HomeConnect, HomeTiles } from "./HomeSettings";
import type { CalendarInfo } from "./useCalendar";
import { useIdle } from "./useIdle";

const PALETTE = [
  "#2f6fb0", "#b4483a", "#3d7a4e", "#8a5a9e", "#b36b00",
  "#167d86", "#b03a75", "#5b6470", "#6b6a1f", "#4a4fb5",
];

interface DraftCalendar {
  id?: string; // missing until it is saved
  name: string;
  color: string;
  account: string | null;
  url?: string; // only for new ones: the server never sends saved links back
}

interface SettingsData {
  version: string;
  first_run: boolean;
  problem: string | null;
  restart_needed: boolean;
  managed: boolean; // Docker decides the address and port
  app_version: string;
  timezone: string;
  week_start: string;
  weeks: number;
  refresh_minutes: number;
  host: string;
  port: number;
  home_url: string | null;
  home_tiles: string[];
  home_names: Record<string, string>;
  accounts: { id: string; username: string }[];
  calendars: DraftCalendar[];
}

interface Found {
  account: string;
  calendars: { id: string; name: string; color: string | null; url: string }[];
}

function nextColor(used: string[]): string {
  return PALETTE.find((color) => !used.includes(color)) ?? PALETTE[used.length % PALETTE.length];
}

function Link({ href, children }: { href: string; children: ReactNode }) {
  return <a href={href} target="_blank" rel="noreferrer">{children}</a>;
}

function ColorPicker({ name, color, onChange }: {
  name: string; color: string; onChange: (color: string) => void;
}) {
  return (
    <div className="colors" role="group" aria-label={`Color for ${name}`}>
      {PALETTE.map((option) => (
        <button
          key={option}
          type="button"
          style={{ background: option }}
          aria-label={option}
          aria-pressed={option === color}
          onClick={() => onChange(option)}
        />
      ))}
      <label>
        Other color
        <input type="color" value={color} onChange={(e) => onChange(e.target.value)} />
      </label>
    </div>
  );
}

function CalendarRow({ calendar, status, source, onChange, onRemove }: {
  calendar: DraftCalendar; status?: CalendarInfo; source: string;
  onChange: (change: Partial<DraftCalendar>) => void; onRemove: () => void;
}) {
  const [picking, setPicking] = useState(false);
  return (
    <li>
      <div className="row">
        <button
          type="button"
          className="swatch"
          style={{ background: calendar.color }}
          aria-expanded={picking}
          aria-label={`Change the color of ${calendar.name}`}
          onClick={() => setPicking(!picking)}
        />
        <input
          aria-label="Calendar name"
          value={calendar.name}
          required
          maxLength={80}
          onChange={(e) => onChange({ name: e.target.value })}
        />
        <span className="source">
          {source}
          {!calendar.id && <b> Not saved yet</b>}
          {status?.error && <em> Problem: {status.error}</em>}
        </span>
        <button type="button" className="quiet" onClick={onRemove}>Remove</button>
      </div>
      {picking && (
        <ColorPicker name={calendar.name} color={calendar.color} onChange={(color) => onChange({ color })} />
      )}
    </li>
  );
}

const LINK_HELP: Record<string, { label: string; steps: ReactNode }> = {
  google: {
    label: "Google",
    steps: (
      <ol>
        <li>On a computer, open <Link href="https://calendar.google.com/calendar/r/settings">Google Calendar settings</Link>.</li>
        <li>Pick the calendar on the left, then find “Integrate calendar”.</li>
        <li>Copy the “Secret address in iCal format” and paste it here.</li>
        <li>Your calendar stays private. Don't use the public address or turn on public access.</li>
      </ol>
    ),
  },
  outlook: {
    label: "Outlook",
    steps: (
      <ol>
        <li>
          Open <Link href="https://outlook.live.com/calendar/">Outlook.com</Link> or{" "}
          <Link href="https://outlook.office.com/calendar/">Outlook for work</Link>, then
          Settings, Calendar, Shared calendars.
        </li>
        <li>Under “Publish a calendar”, choose the calendar and how much detail to share.</li>
        <li>Publish, then copy the ICS link and paste it here.</li>
        <li>Anyone who has this link can see the calendar. Some workplaces turn publishing off.</li>
      </ol>
    ),
  },
  other: {
    label: "Other link",
    steps: <p>Schools, teams and holiday calendars often offer a link that starts with webcal:// or ends in .ics.</p>,
  },
};

function LinkForm({ kind, onAdd }: { kind: string; onAdd: (name: string, url: string) => void }) {
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  function submit(event: FormEvent) {
    event.preventDefault();
    onAdd(name.trim(), url.trim());
    setName("");
    setUrl("");
  }
  return (
    <form onSubmit={submit}>
      {LINK_HELP[kind].steps}
      <label>Name<input value={name} onChange={(e) => setName(e.target.value)} required maxLength={80} /></label>
      <label>
        Calendar link
        <input
          value={url}
          onChange={(e) => setUrl(e.target.value)}
          required
          pattern="\s*(https?|webcals?)://.+"
          title="A link that starts with https:// or webcal://"
          autoComplete="off"
          spellCheck={false}
        />
      </label>
      <button className="primary">Add calendar</button>
    </form>
  );
}

function ICloudForm({ onSignedIn }: { onSignedIn: (found: Found & { version: string }) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const exposed = location.protocol !== "https:" && !["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);
  async function submit(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      onSignedIn(await api("POST", "/api/accounts", { username, password }));
    } catch (problem) {
      setError(sentence(problem));
      setBusy(false);
    }
  }
  return (
    <form onSubmit={submit}>
      <ol>
        <li>
          Sign in at <Link href="https://account.apple.com/account/manage">account.apple.com</Link>,
          open App-Specific Passwords and create one named CalAgg.
        </li>
        <li>Enter it below, not your normal Apple password. Your calendars stay private.</li>
        <li>You can cancel it at any time on that same Apple page.</li>
        <li>For more people, come back here and sign in again. Each person makes their own password.</li>
      </ol>
      {exposed && (
        <p className="notice">
          This page isn't encrypted, so the password would cross your network as plain text.
          Only continue on a network you trust.
        </p>
      )}
      <label>
        Apple Account email
        <input type="email" value={username} onChange={(e) => setUsername(e.target.value)} required autoComplete="off" />
      </label>
      <label>
        App-specific password
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="abcd-efgh-ijkl-mnop"
          required
          autoComplete="off"
        />
      </label>
      {error && <p className="notice" role="alert">{error}</p>}
      <button className="primary" disabled={busy}>{busy ? "Signing in…" : "Sign in to iCloud"}</button>
    </form>
  );
}

function ChooseCalendars({ found, added, onAdd, onClose }: {
  found: Found; added: (calendar: Found["calendars"][number]) => boolean; onAdd: (chosen: Found["calendars"]) => void; onClose: () => void;
}) {
  const [chosen, setChosen] = useState<string[]>([]);
  if (found.calendars.length === 0) return <p>This account has no calendars to add.</p>;
  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        onAdd(found.calendars.filter((c) => chosen.includes(c.url)));
      }}
    >
      <p>Which calendars should CalAgg show?</p>
      {found.calendars.map((c) => (
        <label key={c.url} className="check">
          <input
            type="checkbox"
            disabled={added(c)}
            checked={added(c) || chosen.includes(c.url)}
            onChange={(e) =>
              setChosen(e.target.checked ? [...chosen, c.url] : chosen.filter((u) => u !== c.url))
            }
          />
          {c.name}{added(c) && " (already added)"}
        </label>
      ))}
      <div className="buttons">
        <button className="primary" disabled={chosen.length === 0}>Add selected</button>
        <button type="button" className="quiet" onClick={onClose}>Cancel</button>
      </div>
    </form>
  );
}

function Choice({ label, value, options, onChange }: {
  label: string; value: string | number; options: [string | number, string][]; onChange: (value: string) => void;
}) {
  return (
    <label>
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {options.map(([id, text]) => <option key={id} value={id}>{text}</option>)}
      </select>
    </label>
  );
}

export function Settings({ statuses, onSaved, onIdle }: {
  statuses: CalendarInfo[]; onSaved: () => void; onIdle: () => void;
}) {
  const [saved, setSaved] = useState<SettingsData | null>(null);
  const [draft, setDraft] = useState<SettingsData | null>(null);
  const [adding, setAdding] = useState<string | null>(null);
  const [found, setFound] = useState<Found | null>(null);
  const [message, setMessage] = useState<{ bad: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const dirty = JSON.stringify(saved) !== JSON.stringify(draft);

  const load = useCallback(async () => {
    setMessage(null);
    try {
      const data = await api<SettingsData>("GET", "/api/settings");
      setSaved(data);
      setDraft(
        data.first_run
          ? { ...data, timezone: Intl.DateTimeFormat().resolvedOptions().timeZone || data.timezone }
          : data,
      );
    } catch (error) {
      setMessage({ bad: true, text: sentence(error) });
    }
  }, []);
  useEffect(() => void load(), [load]);

  // The wall drifts back to the calendar, unless there is work to lose.
  useIdle(!dirty && adding === null, 10, onIdle);

  if (!draft || !saved) {
    return (
      <div className="settings">
        <h2>Settings</h2>
        <p>{message ? message.text : "Loading…"}</p>
        {message && <button className="primary" onClick={load}>Try again</button>}
      </div>
    );
  }

  const change = (values: Partial<SettingsData>) => {
    setMessage(null);
    setDraft({ ...draft, ...values });
  };
  const changeCalendar = (index: number, values: Partial<DraftCalendar>) =>
    change({ calendars: draft.calendars.map((c, i) => (i === index ? { ...c, ...values } : c)) });

  function add(items: { name: string; url: string; color?: string | null; account?: string }[]) {
    const calendars = [...draft!.calendars];
    for (const item of items) {
      if (calendars.some((c) => c.url === item.url)) continue;
      const used = calendars.map((c) => c.color);
      const color = item.color && !used.includes(item.color) ? item.color : nextColor(used);
      calendars.push({ name: item.name, url: item.url, color, account: item.account ?? null });
    }
    change({ calendars });
    setAdding(null);
    setFound(null);
  }

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setMessage(null);
    try {
      await task();
    } catch (error) {
      setMessage({ bad: true, text: sentence(error) });
    }
    setBusy(false);
  }

  const save = () =>
    run(async () => {
      const data = await api<SettingsData>("PUT", "/api/settings", draft);
      setSaved(data);
      setDraft(data);
      setMessage({ bad: false, text: "Saved." });
      onSaved();
    });

  function signedIn(result: Found & { version: string }) {
    setFound(result);
    refreshConnections();
  }

  // Sign-ins are saved at once; this keeps any other unsaved edits.
  function refreshConnections() {
    void api<SettingsData>("GET", "/api/settings").then((data) => {
      setSaved(data);
      setDraft((d) => d && { ...d, version: data.version, accounts: data.accounts, home_url: data.home_url, first_run: false });
    }).catch((error) => setMessage({ bad: true, text: sentence(error) }));
  }

  const disconnectHome = () => {
    if (!confirm("Disconnect Home Assistant? This removes its token and tiles from CalAgg.")) return;
    void run(async () => {
      const data = await api<SettingsData>("DELETE", "/api/home/connection");
      setSaved(data);
      setDraft({ ...draft, version: data.version, home_url: null, home_tiles: [], home_names: {} });
      onSaved();
    });
  };

  const signOut = (id: string, username: string) => {
    if (!confirm(`Sign out ${username}? Its calendars will be removed from CalAgg. Nothing changes in iCloud.`)) return;
    void run(async () => {
      const data = await api<SettingsData>("DELETE", `/api/accounts/${encodeURIComponent(id)}`);
      setSaved(data);
      setDraft({
        ...draft, version: data.version, accounts: data.accounts,
        calendars: draft.calendars.filter((c) => c.account !== id),
      });
      onSaved();
    });
  };

  const source = (c: DraftCalendar) =>
    c.account ? `iCloud, ${draft.accounts.find((a) => a.id === c.account)?.username ?? "signed out"}` : "Private link";
  const zones = Intl.supportedValuesOf("timeZone");
  if (!zones.includes(draft.timezone)) zones.unshift(draft.timezone);
  const hosts: [string, string][] = [["127.0.0.1", "Only this device"], ["0.0.0.0", "Any device on the home network"]];
  if (!hosts.some(([id]) => id === draft.host)) hosts.push([draft.host, draft.host]);

  return (
    <div className="settings">
      <h2>Settings</h2>
      {draft.problem && (
        <p className="notice" role="alert">
          Fix this in the file before saving here: {draft.problem}. CalAgg is still using the last good settings.
        </p>
      )}
      {draft.restart_needed && <p className="notice">Restart CalAgg to use the new network settings.</p>}

      <section>
        <h3>Calendars</h3>
        {draft.calendars.length === 0 && <p>No calendars yet. Add the first one below.</p>}
        <ul>
          {draft.calendars.map((c, i) => (
            <CalendarRow
              key={c.id ?? c.url}
              calendar={c}
              source={source(c)}
              status={statuses.find((s) => s.id === c.id)}
              onChange={(values) => changeCalendar(i, values)}
              onRemove={() => change({ calendars: draft.calendars.filter((_, n) => n !== i) })}
            />
          ))}
        </ul>

        <h4>Add a calendar</h4>
        <div className="buttons">
          {[["icloud", "iCloud"], ...Object.entries(LINK_HELP).map(([id, h]) => [id, h.label])].map(([id, label]) => (
            <button
              key={id}
              type="button"
              className="choice"
              aria-pressed={adding === id}
              onClick={() => {
                setAdding(adding === id ? null : id);
                setFound(null);
              }}
            >
              {label}
            </button>
          ))}
        </div>
        {adding && (
          <div className="add">
            {found ? (
              <ChooseCalendars
                key={found.account}
                found={found}
                added={(f) => draft.calendars.some((c) => c.id === f.id || c.url === f.url)}
                onAdd={(chosen) => add(chosen.map(({ name, color, url }) => ({ name, color, url, account: found.account })))}
                onClose={() => { setFound(null); setAdding(null); }}
              />
            ) : adding === "icloud" ? (
              <ICloudForm onSignedIn={signedIn} />
            ) : (
              <LinkForm key={adding} kind={adding} onAdd={(name, url) => add([{ name, url }])} />
            )}
          </div>
        )}
      </section>

      {draft.accounts.length > 0 && (
        <section>
          <h3>Signed-in accounts</h3>
          <ul>
            {draft.accounts.map((a) => (
              <li key={a.id} className="row">
                <span className="source">iCloud, {a.username}</span>
                <button
                  type="button"
                  className="quiet"
                  disabled={busy}
                  onClick={() => run(async () => {
                    setFound(await api<Found>("GET", `/api/accounts/${encodeURIComponent(a.id)}/calendars`));
                    setAdding("icloud");
                  })}
                >
                  Add more calendars
                </button>
                <button type="button" className="quiet" disabled={busy} onClick={() => signOut(a.id, a.username)}>Sign out</button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section>
        <h3>Home Assistant</h3>
        {draft.home_url ? (
          <>
            <div className="row">
              <span className="source">Connected to {draft.home_url}</span>
              <button type="button" className="quiet" disabled={busy} onClick={disconnectHome}>Disconnect</button>
            </div>
            <HomeTiles
              tiles={draft.home_tiles}
              names={draft.home_names}
              onChange={(home_tiles) => change({ home_tiles })}
              onRename={(id, name) => change({ home_names: { ...draft.home_names, [id]: name } })}
            />
          </>
        ) : (
          <HomeConnect onConnected={() => { refreshConnections(); onSaved(); }} />
        )}
      </section>

      <section className="fields">
        <h3>Display</h3>
        <Choice label="Time zone" value={draft.timezone} options={zones.map((z) => [z, z.replaceAll("_", " ")])} onChange={(timezone) => change({ timezone })} />
        <Choice label="Week starts on" value={draft.week_start} options={[["sunday", "Sunday"], ["monday", "Monday"]]} onChange={(week_start) => change({ week_start })} />
        <Choice label="Weeks in month view" value={draft.weeks} options={[1, 2, 3, 4, 5, 6].map((n) => [n, String(n)])} onChange={(n) => change({ weeks: Number(n) })} />
        <label>
          Check for changes every (minutes)
          <input type="number" min={1} max={1440} value={draft.refresh_minutes || ""} onChange={(e) => change({ refresh_minutes: Number(e.target.value) })} />
        </label>
      </section>

      <section className="fields">
        <h3>Network</h3>
        {draft.managed ? <p>The address and port are set by the Docker container.</p> : <>
        <Choice label="Who can open CalAgg" value={draft.host} options={hosts} onChange={(host) => change({ host })} />
        <label>
          Port
          <input type="number" min={1} max={65535} value={draft.port || ""} onChange={(e) => change({ port: Number(e.target.value) })} />
        </label>
        </>}
        <p>CalAgg has no password, so anyone who can open it can also change these settings and use the Home tab.</p>
        <p>CalAgg {draft.app_version}</p>
      </section>

      {(dirty || message) && (
        <div className="save">
          <span role="status" className={message?.bad ? "bad" : ""}>{message?.text ?? "You have unsaved changes."}</span>
          {dirty && <button type="button" className="quiet" disabled={busy} onClick={load}>Discard</button>}
          {dirty && <button type="button" className="primary" disabled={busy} onClick={save}>{busy ? "Saving…" : "Save changes"}</button>}
        </div>
      )}
    </div>
  );
}
