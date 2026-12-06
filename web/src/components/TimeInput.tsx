import { useEffect, useState } from "react";
import { Icon } from "./Icon";
import { addMinutes, fmt12, fmtDuration, parseTime, Slot, slotsText, toMinutes } from "../lib/time";
import { cls } from "../lib/format";

/**
 * A time box you type into: "9", "930", "9:30", "2pm", "14:00" … It tidies the text to "9:30 am" when you
 * leave it, and ↑ / ↓ move it by 15 minutes. `value` and `onChange` use 24-hour "HH:MM" ("" when empty).
 */
export function TimeInput({
  value,
  onChange,
  id,
  label,
  placeholder = "e.g. 9:30 or 2 pm",
  required,
  invalid,
}: {
  value: string;
  onChange: (v: string) => void;
  id?: string;
  label?: string;
  placeholder?: string;
  required?: boolean;
  invalid?: boolean;
}) {
  const [text, setText] = useState(value ? fmt12(value) : "");
  const [focused, setFocused] = useState(false);
  useEffect(() => {
    if (!focused) setText(value ? fmt12(value) : "");
  }, [value, focused]);
  const parsed = parseTime(text);
  const bad = !!text.trim() && !parsed;
  return (
    <div className="time-in">
      <input
        id={id}
        aria-label={label}
        inputMode="text"
        autoComplete="off"
        placeholder={placeholder}
        required={required}
        className={cls((bad || invalid) && "bad")}
        aria-invalid={bad || invalid || undefined}
        value={text}
        onFocus={() => setFocused(true)}
        onChange={(e) => {
          setText(e.target.value);
          const p = parseTime(e.target.value);
          if (p || !e.target.value.trim()) onChange(p || "");
        }}
        onBlur={() => {
          setFocused(false);
          if (parsed) setText(fmt12(parsed));
        }}
        onKeyDown={(e) => {
          if (e.key !== "ArrowUp" && e.key !== "ArrowDown") return;
          e.preventDefault();
          const base = parsed || value || "09:00";
          const next = addMinutes(base, e.key === "ArrowUp" ? 15 : -15);
          setText(fmt12(next));
          onChange(next);
        }}
      />
      {focused && text.trim() && (
        <span className={cls("time-hint", bad && "bad")}>{bad ? "Not a time" : fmt12(parsed!)}</span>
      )}
    </div>
  );
}

/**
 * A list of time slots (start – end), one row each, for the timetable generator and Settings.
 * With `name`, it also renders a hidden input holding "09:30-11:00, 11:15-12:45" for plain forms.
 */
export function SlotEditor({ slots, onChange, name }: { slots: Slot[]; onChange: (s: Slot[]) => void; name?: string }) {
  const set = (i: number, s: Partial<Slot>) => onChange(slots.map((x, j) => (j === i ? { ...x, ...s } : x)));
  const sorted = [...slots].filter((s) => s.start && s.end).sort((a, b) => a.start.localeCompare(b.start));
  const overlap = sorted.some((s, i) => i > 0 && s.start < sorted[i - 1].end);
  const add = () => {
    const last = sorted[sorted.length - 1];
    const len = last ? toMinutes(last.end) - toMinutes(last.start) : 90;
    const start = last ? addMinutes(last.end, 15) : "09:30";
    onChange([...slots, { start, end: addMinutes(start, len > 0 ? len : 90) }]);
  };
  return (
    <div className="slots">
      {name && <input type="hidden" name={name} value={slotsText(slots.filter((s) => s.start && s.end))} />}
      {slots.map((s, i) => {
        const len = s.start && s.end ? toMinutes(s.end) - toMinutes(s.start) : 0;
        return (
          <div className="slot-row" key={i}>
            <TimeInput value={s.start} onChange={(v) => set(i, { start: v })} label={`Slot ${i + 1} start`} placeholder="Start" />
            <span className="muted">to</span>
            <TimeInput value={s.end} onChange={(v) => set(i, { end: v })} label={`Slot ${i + 1} end`} placeholder="End" invalid={!!s.start && !!s.end && len <= 0} />
            <span className={cls("small", len > 0 ? "muted" : "att-low")} style={{ minWidth: 76 }}>
              {s.start && s.end ? (len > 0 ? fmtDuration(len) : "ends before start") : ""}
            </span>
            <button type="button" className="sm" aria-label={`Remove slot ${i + 1}`} title="Remove" onClick={() => onChange(slots.filter((_, j) => j !== i))}>
              <Icon n="x" />
            </button>
          </div>
        );
      })}
      <div className="row" style={{ gap: 10 }}>
        <button type="button" className="sm" onClick={add}>
          <Icon n="plus" />
          Add slot
        </button>
        {overlap && <span className="small att-low">Some slots overlap.</span>}
        {!slots.length && <span className="small muted">No slots yet.</span>}
      </div>
    </div>
  );
}
