import { useEffect, useRef, useState } from "react";
import type { CSSProperties, MouseEvent } from "react";
import { addDays, dayIn, formatDay, formatRange, formatTime } from "./dates";
import { HomeDashboard } from "./HomeDashboard";
import { Settings } from "./Settings";
import { useCalendar, useNow } from "./useCalendar";
import type { CalendarData, CalendarEvent, CalendarInfo } from "./useCalendar";

const MAX_PER_DAY = 4;
const IDLE_MS = 2 * 60_000; // then the wall goes back to Today and Tomorrow
const VIEWS = { month: "Month", week: "Week" } as const;
type View = keyof typeof VIEWS;
type Colors = Map<string, string>;

function eventsOn(events: CalendarEvent[], day: string): CalendarEvent[] {
  return events
    .filter((e) => e.first_day <= day && day <= e.last_day)
    .sort((a, b) => Number(b.all_day) - Number(a.all_day) || a.start.localeCompare(b.start));
}

/** One solid color, or stripes when an event is on several calendars. */
function eventColor(event: CalendarEvent, colors: Colors): CSSProperties {
  const used = event.calendars.map((id) => colors.get(id) ?? "#5b6470");
  const share = 100 / used.length;
  const stops = used.map((color, i) => `${color} ${i * share}% ${(i + 1) * share}%`);
  return { "--color": used[0], "--bar": `linear-gradient(${stops.join(", ")})` } as CSSProperties;
}

function timeLabel(event: CalendarEvent, day: string): string {
  if (event.all_day) return "All day";
  if (event.first_day === event.last_day) {
    return event.start === event.end
      ? formatTime(event.start)
      : formatRange(event.start, event.end);
  }
  if (day === event.first_day) return `From ${formatTime(event.start)}`;
  if (day === event.last_day) return `Until ${formatTime(event.end)}`;
  return "All day";
}

function Agenda({ title, day, data, colors, now }: {
  title: string; day: string; data: CalendarData; colors: Colors; now?: Date;
}) {
  const events = eventsOn(data.events, day);
  return (
    <section className="agenda">
      <h2>{title}</h2>
      {events.length === 0 && <p className="empty">Nothing planned</p>}
      <ul>
        {events.map((event) => (
          <li
            key={event.id}
            className={now && !event.all_day && new Date(event.end) < now ? "past" : ""}
            style={eventColor(event, colors)}
          >
            <span className="when">{timeLabel(event, day)}</span>
            <strong>{event.title}</strong>
            {event.location && <span className="where">{event.location}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

interface CellProps {
  day: string;
  today: string;
  selected: boolean;
  data: CalendarData;
  colors: Colors;
  onPick: (day: string) => void;
}

function cellClass({ day, today, selected }: CellProps): string {
  return `day ${day === today ? "today" : day < today ? "past" : ""} ${selected ? "selected" : ""}`;
}

/** The date is the real button (for keyboards); a tap anywhere in the cell works too. */
function DateButton({ day, selected, options }: {
  day: string; selected: boolean; options: Intl.DateTimeFormatOptions;
}) {
  return (
    <button
      className="number"
      aria-pressed={selected}
      aria-label={formatDay(day, { weekday: "long", month: "long", day: "numeric" })}
    >
      {formatDay(day, options)}
    </button>
  );
}

function WeekDay(props: CellProps) {
  const { day, selected, data, colors, onPick } = props;
  return (
    <div className={cellClass(props)} onClick={() => onPick(day)}>
      <div className="week-date">
        <span>{formatDay(day, { weekday: "short" })}</span>
        <DateButton day={day} selected={selected} options={{ day: "numeric" }} />
      </div>
      <ul>
        {eventsOn(data.events, day).map((event) => (
          <li key={event.id} className={event.all_day ? "card all-day" : "card"} style={eventColor(event, colors)}>
            {!event.all_day && <span className="when">{timeLabel(event, day)}</span>}
            <strong>{event.title}</strong>
            {event.location && <span className="where">{event.location}</span>}
          </li>
        ))}
      </ul>
    </div>
  );
}

function DayCell(props: CellProps) {
  const { day, selected, data, colors, onPick } = props;
  const events = eventsOn(data.events, day);
  const shown = events.length > MAX_PER_DAY ? events.slice(0, MAX_PER_DAY - 1) : events;
  const firstOfMonth = day.endsWith("-01") || day === data.start;
  return (
    <div className={`${cellClass(props)} ${events.length <= 2 ? "roomy" : ""}`} onClick={() => onPick(day)}>
      <DateButton
        day={day}
        selected={selected}
        options={firstOfMonth ? { month: "short", day: "numeric" } : { day: "numeric" }}
      />
      {shown.map((event) => (
        <div key={event.id} className={event.all_day ? "chip all-day" : "chip"} style={eventColor(event, colors)}>
          {!event.all_day && day === event.first_day && <time>{formatTime(event.start, true)}</time>}
          <span>{event.title}</span>
        </div>
      ))}
      {events.length > shown.length && <div className="more">{events.length - shown.length} more</div>}
    </div>
  );
}

/** Tap a calendar to hide or show its events on this device. */
function Legend({ calendars, hidden, onToggle, offline, now }: {
  calendars: CalendarInfo[]; hidden: string[]; onToggle: (id: string) => void; offline: boolean; now: Date;
}) {
  function problem(calendar: CalendarInfo): string {
    if (!calendar.error) return "";
    if (!calendar.updated) return "not loading";
    const hours = Math.floor((now.getTime() - Date.parse(calendar.updated)) / 3_600_000);
    if (hours < 1) return ""; // a brief hiccup is not worth a warning
    return hours < 48 ? `${hours}h old` : `${Math.floor(hours / 24)} days old`;
  }
  return (
    <div className="legend">
      {calendars.map((c) => (
        <button
          key={c.id}
          className="key"
          aria-pressed={!hidden.includes(c.id)}
          title={hidden.includes(c.id) ? `Show ${c.name}` : `Hide ${c.name}`}
          onClick={() => onToggle(c.id)}
        >
          <i style={{ borderColor: c.color, background: hidden.includes(c.id) ? "none" : c.color }} />
          <span>{c.name}</span>
          {problem(c) && <em>{problem(c)}</em>}
        </button>
      ))}
      {offline && <em>Can't reach CalAgg. Showing the last update.</em>}
    </div>
  );
}

/** The picked day. Escape or two idle minutes clear it. */
function useSelectedDay() {
  const [selected, setSelected] = useState<string | null>(null);
  useEffect(() => {
    if (!selected) return;
    const clear = () => setSelected(null);
    let timer = window.setTimeout(clear, IDLE_MS);
    const onActivity = (event: Event) => {
      if (event instanceof KeyboardEvent && event.key === "Escape") return clear();
      clearTimeout(timer);
      timer = window.setTimeout(clear, IDLE_MS);
    };
    const kinds = ["pointerdown", "keydown", "wheel", "touchmove"];
    kinds.forEach((kind) => window.addEventListener(kind, onActivity, { passive: true }));
    return () => {
      clearTimeout(timer);
      kinds.forEach((kind) => window.removeEventListener(kind, onActivity));
    };
  }, [selected]);
  return [selected, setSelected] as const;
}

/** Month or week, remembered when the Pi restarts. */
function useView() {
  const [view, setView] = useState<View>(() =>
    localStorage.getItem("calagg-view") === "week" ? "week" : "month",
  );
  useEffect(() => localStorage.setItem("calagg-view", view), [view]);
  return [view, setView] as const;
}

/** Calendars switched off on this device. */
function useHidden() {
  const [hidden, setHidden] = useState<string[]>(() => {
    try {
      const stored = JSON.parse(localStorage.getItem("calagg-hidden") ?? "[]");
      return Array.isArray(stored) ? stored : [];
    } catch {
      return [];
    }
  });
  useEffect(() => localStorage.setItem("calagg-hidden", JSON.stringify(hidden)), [hidden]);
  const toggle = (id: string) =>
    setHidden((ids) => (ids.includes(id) ? ids.filter((i) => i !== id) : [...ids, id]));
  return [hidden, toggle] as const;
}

/** An event on several calendars stays until all of them are hidden. */
function withoutHidden(data: CalendarData, hidden: string[]): CalendarData {
  const events = data.events
    .map((e) => ({ ...e, calendars: e.calendars.filter((id) => !hidden.includes(id)) }))
    .filter((e) => e.calendars.length > 0);
  return { ...data, events };
}

export function App() {
  const { data: everything, offline, reload } = useCalendar();
  const now = useNow();
  const [picked, setPicked] = useSelectedDay();
  const [view, setView] = useView();
  const [open, setOpen] = useState<"home" | "settings" | null>(null); // in place of the calendar
  const [hidden, toggleHidden] = useHidden();
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    // On a phone the panel sits above the calendar and may be scrolled away.
    if (picked) panel.current?.scrollIntoView({ block: "nearest" });
  }, [picked]);
  if (!everything) {
    return <p className="loading">{offline ? "Can't reach CalAgg. Trying again…" : "Loading calendars…"}</p>;
  }

  const data = withoutHidden(everything, hidden);
  const today = dayIn(data.timezone, now);
  const days = Array.from({ length: view === "week" ? 7 : data.days }, (_, i) => addDays(data.start, i));
  const colors: Colors = new Map(data.calendars.map((c) => [c.id, c.color]));
  const clock = new Intl.DateTimeFormat("en-US", {
    timeZone: data.timezone, hour: "numeric", minute: "2-digit",
  }).format(now);

  const selected = picked && days.includes(picked) ? picked : null;
  const pick = (day: string) => setPicked(day === selected ? null : day);
  const clickOff = (event: MouseEvent) => {
    if (!(event.target as Element).closest(".day, footer")) setPicked(null);
  };
  const page = open === "home" && !data.home ? null : open;
  const show = (next: typeof open) => {
    setPicked(null);
    setOpen(next);
  };
  const Cell = view === "week" ? WeekDay : DayCell;

  return (
    <div className="wall">
      <aside ref={panel}>
        <header>
          <div className="clock">{clock}</div>
          <h1>{formatDay(today, { weekday: "long", month: "long", day: "numeric" })}</h1>
        </header>
        {selected ? (
          <>
            <button className="back" onClick={() => setPicked(null)}>← Today and tomorrow</button>
            <Agenda
              title={formatDay(selected, { weekday: "long", month: "long", day: "numeric" })}
              day={selected}
              data={data}
              colors={colors}
            />
          </>
        ) : (
          <>
            <Agenda title="Today" day={today} data={data} colors={colors} now={now} />
            <Agenda title="Tomorrow" day={addDays(today, 1)} data={data} colors={colors} />
          </>
        )}
      </aside>
      <main onClick={clickOff}>
        {page === "settings" ? (
          <Settings statuses={data.calendars} onSaved={reload} onIdle={() => setOpen(null)} />
        ) : page === "home" ? (
          <HomeDashboard onIdle={() => setOpen(null)} />
        ) : (<>
        {view === "month" && (
          <div className="weekdays">
            {days.slice(0, 7).map((day) => <span key={day}>{formatDay(day, { weekday: "short" })}</span>)}
          </div>
        )}
        <div className={`grid ${view}`}>
          {days.map((day) => (
            <Cell
              key={day}
              day={day}
              today={today}
              selected={day === selected}
              data={data}
              colors={colors}
              onPick={pick}
            />
          ))}
        </div>
        </>)}
        <footer>
          {data.calendars.length === 0 && !page && <p>No calendars yet. Add one in Settings.</p>}
          <Legend calendars={data.calendars} hidden={hidden} onToggle={toggleHidden} offline={offline} now={now} />
          <nav>
            {(Object.keys(VIEWS) as View[]).map((id) => (
              <button key={id} aria-pressed={!page && view === id}
                onClick={() => {
                  setView(id);
                  setOpen(null);
                }}
              >
                {VIEWS[id]}
              </button>
            ))}
            {data.home && <button aria-pressed={page === "home"} onClick={() => show("home")}>Home</button>}
            <button aria-pressed={page === "settings"} onClick={() => show("settings")}>Settings</button>
          </nav>
        </footer>
      </main>
    </div>
  );
}
