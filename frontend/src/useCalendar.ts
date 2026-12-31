import { useCallback, useEffect, useState } from "react";

export interface CalendarInfo {
  id: string;
  name: string;
  color: string;
  updated: string | null;
  error: string | null;
}

export interface CalendarEvent {
  id: string;
  title: string;
  location: string;
  all_day: boolean;
  start: string;
  end: string;
  first_day: string;
  last_day: string;
  calendars: string[];
}

export interface CalendarData {
  home: boolean; // Home Assistant is connected
  timezone: string;
  start: string;
  days: number;
  calendars: CalendarInfo[];
  events: CalendarEvent[];
}

/** Reloads every minute and keeps showing the last data if the server is away. */
export function useCalendar() {
  const [data, setData] = useState<CalendarData | null>(null);
  const [offline, setOffline] = useState(false);
  const [round, setRound] = useState(0);
  const reload = useCallback(() => setRound((n) => n + 1), []);

  useEffect(() => {
    let stopped = false;
    let timer: number;
    async function load() {
      let ok = false;
      try {
        const response = await fetch("/api/calendar", { signal: AbortSignal.timeout(20_000) });
        if (!response.ok) throw new Error(`HTTP ${response.status}`);
        const next: CalendarData = await response.json();
        if (stopped) return;
        setData(next);
        // Right after startup the first downloads may still be running.
        ok = next.calendars.every((c) => c.updated || c.error);
        setOffline(false);
      } catch {
        if (stopped) return;
        setOffline(true);
      }
      timer = window.setTimeout(load, ok ? 60_000 : 3_000);
    }
    load();
    return () => {
      stopped = true;
      clearTimeout(timer);
    };
  }, [round]);

  return { data, offline, reload };
}

export function useNow(): Date {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(new Date()), 1_000);
    return () => clearInterval(timer);
  }, []);
  return now;
}
