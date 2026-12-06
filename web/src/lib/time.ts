// Times typed by people ("9", "930", "9:30", "9.30", "2pm", "2:30 PM", "14:00") as 24-hour "HH:MM".

/**
 * Reads a typed time. Without am/pm, 1–7 o'clock is taken as afternoon or evening (1 → 13:00), because
 * classes and meetings don't start in the small hours; type "7 am" (or "07:00") for early morning.
 */
export function parseTime(text: string): string | null {
  const t = text.trim().toLowerCase().replace(/\s+/g, " ");
  if (!t) return null;
  const m = t.match(/^(\d{1,2})(?:\s*[:.\s]\s*(\d{2})|(\d{2}))?\s*(a|am|a\.m\.|p|pm|p\.m\.)?$/);
  if (!m) return null;
  let h = Number(m[1]);
  const min = Number(m[2] ?? m[3] ?? 0);
  const ap = m[4] ? m[4][0] : null;
  if (min > 59) return null;
  if (ap) {
    if (h < 1 || h > 12) return null;
    if (ap === "p" && h < 12) h += 12;
    if (ap === "a" && h === 12) h = 0;
  } else {
    if (h > 23) return null;
    if (h >= 1 && h <= 7 && m[1].length === 1) h += 12;
  }
  return `${String(h).padStart(2, "0")}:${String(min).padStart(2, "0")}`;
}

export const toMinutes = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));

export const fromMinutes = (m: number) => {
  const x = Math.max(0, Math.min(23 * 60 + 59, Math.round(m)));
  return `${String(Math.floor(x / 60)).padStart(2, "0")}:${String(x % 60).padStart(2, "0")}`;
};

export const addMinutes = (hhmm: string, n: number) => fromMinutes(toMinutes(hhmm) + n);

/** "14:05" → "2:05 pm" */
export function fmt12(hhmm: string): string {
  const h = Number(hhmm.slice(0, 2));
  return `${h % 12 || 12}:${hhmm.slice(3, 5)} ${h < 12 ? "am" : "pm"}`;
}

/** 90 → "1 h 30 min" */
export function fmtDuration(minutes: number): string {
  if (minutes <= 0) return "";
  const h = Math.floor(minutes / 60),
    m = minutes % 60;
  return [h ? `${h} h` : "", m ? `${m} min` : ""].filter(Boolean).join(" ");
}

export type Slot = { start: string; end: string };

/** "09:30-11:00, 11:15-12:45" → slots (anything unreadable is skipped) */
export function parseSlots(text: unknown): Slot[] {
  return String(text || "")
    .split(",")
    .map((s) => s.split("-").map((x) => parseTime(x)))
    .filter((p): p is [string, string] => p.length === 2 && !!p[0] && !!p[1])
    .map(([start, end]) => ({ start, end }));
}

export const slotsText = (slots: Slot[]) => slots.map((s) => `${s.start}-${s.end}`).join(", ");
