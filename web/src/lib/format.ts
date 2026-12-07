export const num = (v: unknown, d = 1): string =>
  v === null || v === undefined ? "–" : Number(v).toFixed(d).replace(/\.0+$/, "");
export const pct = (v: unknown): string => (v === null || v === undefined ? "–" : num(v) + "%");
export const label = (s: unknown): string => String(s || "").replace(/_/g, " ");
export const fmtDate = (s?: string | null): string =>
  s ? new Date(s.replace(" ", "T")).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "–";
export const fmtDT = (s?: string | null): string =>
  s
    ? new Date(s.replace(" ", "T")).toLocaleString("en-IN", {
        day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
      })
    : "–";
export const time = (s?: string | null): string => (s ? s.slice(11, 16) : "");
export const ymd = (d: Date): string =>
  `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
export const stripTitle = (n: string) => n.replace(/^(Dr|Mr|Ms|Mrs|Prof)\.?\s+/i, "");
export const initials = (n?: string | null): string =>
  stripTitle(String(n || "?")).split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();
export const inr = (v: unknown): string =>
  "₹" + Number(v || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 });
export const greeting = (): string => {
  const h = new Date().getHours();
  return "Good " + (h < 12 ? "morning" : h < 17 ? "afternoon" : "evening");
};
export const cls = (...xs: (string | false | null | undefined | 0)[]) => xs.filter(Boolean).join(" ");

export const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
export const daysOf = (v: unknown): number[] =>
  Array.isArray(v) ? v.map(Number) : String(v || "").split(",").filter((x) => x !== "").map(Number);
export const daysText = (v: unknown): string => {
  const d = daysOf(v);
  return d.length ? d.map((x) => DAYS[x]).join(", ") : "No class days";
};

// batch timing and the common batch types (days + timing)
export const TIMING_LABEL: Record<string, string> = { morning: "Morning", afternoon: "Afternoon", full_day: "Full day" };
export const BATCH_TYPES: { k: string; l: string; days: number[]; timing: string }[] = [
  { k: "mf_morning", l: "Mon–Fri · Morning", days: [0, 1, 2, 3, 4], timing: "morning" },
  { k: "mf_afternoon", l: "Mon–Fri · Afternoon", days: [0, 1, 2, 3, 4], timing: "afternoon" },
  { k: "mw_full", l: "Mon–Wed · Full day", days: [0, 1, 2], timing: "full_day" },
  { k: "ts_full", l: "Thu–Sat · Full day", days: [3, 4, 5], timing: "full_day" },
];
/** "Mon–Fri · Morning" for a known batch type, otherwise the days and the timing. */
export const batchTypeText = (classDays: unknown, timing?: string | null): string => {
  const d = daysOf(classDays).sort().join(",");
  const t = timing || "full_day";
  const known = BATCH_TYPES.find((x) => x.days.join(",") === d && x.timing === t);
  return known ? known.l : daysText(classDays) + " · " + (TIMING_LABEL[t] || t);
};

export const ROLE_LABEL: Record<string, string> = {
  student: "Student", faculty: "Faculty", mentor: "Mentor", dept_head: "Department head",
  academic_head: "Academic head", sales_head: "Sales head", operations: "Department of Operations", admin: "Admin",
};

export function debounce<A extends unknown[]>(fn: (...a: A) => void, ms = 300) {
  let t: ReturnType<typeof setTimeout>;
  return (...a: A) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...a), ms);
  };
}

/** "2026-11" → "November 2026" */
export const monthLabel = (ym: string) => new Date(ym + "-01T00:00").toLocaleDateString("en-IN", { month: "long", year: "numeric" });

/** a mark out of 10 as a colour class: 8+ good, 5–7 middling, below 5 weak */
export const ratingCls = (n: number | null | undefined) => (n == null ? "" : n >= 8 ? "rate-hi" : n >= 5 ? "rate-mid" : "rate-lo");
