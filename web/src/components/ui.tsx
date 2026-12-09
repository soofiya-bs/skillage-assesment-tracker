import { ButtonHTMLAttributes, forwardRef, InputHTMLAttributes, ReactNode, useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { Icon } from "./Icon";
import { cls, label, num } from "../lib/format";

// disable a button and show a spinner while an async action runs
export function useBusy(): [boolean, (fn: () => Promise<unknown> | unknown) => Promise<void>] {
  const [busy, setBusy] = useState(false);
  const live = useRef(true);
  const running = useRef(false);
  useEffect(() => {
    live.current = true;
    return () => {
      live.current = false;
    };
  }, []);
  const run = useCallback(async (fn: () => Promise<unknown> | unknown) => {
    if (running.current) return;
    running.current = true;
    setBusy(true);
    try {
      await fn();
    } finally {
      running.current = false;
      if (live.current) setBusy(false);
    }
  }, []);
  return [busy, run];
}

type BusyProps = ButtonHTMLAttributes<HTMLButtonElement> & { busy?: boolean };
export const BusyButton = forwardRef<HTMLButtonElement, BusyProps>(({ busy, className, disabled, ...rest }, ref) => (
  <button ref={ref} className={cls(className, busy && "busy")} disabled={busy || disabled} {...rest} />
));

// a password box with an eye button to show or hide what was typed (hidden again after each submit)
type PasswordProps = Omit<InputHTMLAttributes<HTMLInputElement>, "type">;
export const PasswordInput = forwardRef<HTMLInputElement, PasswordProps>(({ className, ...rest }, ref) => {
  const [shown, setShown] = useState(false);
  return (
    <div className="pw-wrap">
      <input ref={ref} type={shown ? "text" : "password"} className={className} autoCapitalize="off" spellCheck={false} {...rest} />
      <button
        type="button"
        className="pw-eye"
        aria-label={shown ? "Hide password" : "Show password"}
        aria-pressed={shown}
        title={shown ? "Hide password" : "Show password"}
        onClick={() => setShown((v) => !v)}
      >
        <Icon n={shown ? "eye-off" : "eye"} />
      </button>
    </div>
  );
});

export const Badge = ({ s, txt }: { s?: string | null; txt?: string }) => <span className={`badge b-${s ?? ""}`}>{txt || label(s)}</span>;

export const EmptyState = ({ msg, ic = "inbox" }: { msg: ReactNode; ic?: string }) => (
  <div className="empty">
    <Icon n={ic} />
    {msg}
  </div>
);

export const Kpi = ({ ic, l, v, alert = false }: { ic: string; l: string; v: ReactNode; alert?: boolean }) => (
  <div className={cls("kpi", alert && "alert")}>
    <div className="ki">
      <Icon n={ic} />
    </div>
    <div>
      <div className="l">{l}</div>
      <div className="v">{v}</div>
    </div>
  </div>
);

export const Bar = ({ v, c = "" }: { v?: number | null; c?: string }) => (
  <div className={cls("bar", c)}>
    <i style={{ width: `${Math.max(0, Math.min(100, v || 0))}%` }} />
  </div>
);

export const Trend = ({ t }: { t?: number | null }) =>
  t === null || t === undefined ? (
    <>–</>
  ) : t >= 3 ? (
    <span style={{ color: "var(--ok)" }}>▲ {num(t, 0)}</span>
  ) : t <= -3 ? (
    <span style={{ color: "var(--danger)" }}>▼ {num(Math.abs(t), 0)}</span>
  ) : (
    <>●</>
  );

export const Skeleton = () => (
  <>
    <div className="skel" style={{ height: 56, marginBottom: 18 }} />
    <div className="kpis">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="skel" style={{ height: 72 }} />
      ))}
    </div>
    <div className="skel" style={{ height: 320 }} />
  </>
);

export const ErrorCard = ({ error }: { error: unknown }) => <div className="card empty">{(error as Error)?.message || "Something went wrong"}</div>;

// shows the skeleton while loading and the error card on failure, like every page did before
export function Loaded<T>({ q, children }: { q: { data: T | undefined; error: unknown; isLoading: boolean }; children: (d: T) => ReactNode }) {
  if (q.error && q.data === undefined) return <ErrorCard error={q.error} />;
  if (q.data === undefined) return <Skeleton />;
  return <>{children(q.data)}</>;
}

// page numbers for server-side paged lists
export function Pager({ total, page, per, what, go }: { total: number; page: number; per: number; what: string; go: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / per));
  if (total <= per)
    return (
      <div className="pager">
        <span className="small muted">
          {total} {what}
        </span>
      </div>
    );
  const from = (page - 1) * per + 1,
    to = Math.min(total, page * per);
  return (
    <div className="pager">
      <span className="small muted">
        {from}–{to} of {total} {what}
      </span>
      <span className="spacer" />
      <button className="sm" disabled={page <= 1} aria-label="Previous page" onClick={() => go(page - 1)}>
        <Icon n="left" />
      </button>
      <span className="small">
        Page {page} of {pages}
      </span>
      <button className="sm" disabled={page >= pages} aria-label="Next page" onClick={() => go(page + 1)}>
        <Icon n="right" />
      </button>
    </div>
  );
}

// long lists sit in a short scrolling panel; "View all" opens the full list on the page
export function ScrollBox({ n, what, children, footer }: { n: number; what: string; children: ReactNode; footer?: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [overflow, setOverflow] = useState(false);
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const fit = () => setOverflow(el.scrollHeight > el.clientHeight + 4); // no button when everything already fits
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(el);
    if (el.firstElementChild) ro.observe(el.firstElementChild);
    return () => ro.disconnect();
  });
  return (
    <>
      <div className={cls("tablewrap scrollbox", open && "expanded")} ref={box}>
        {children}
      </div>
      {footer}
      <div className="lb-toggle" hidden={!overflow && !open}>
        <button
          className="sm"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
            if (open) box.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
          }}
        >
          <Icon n={open ? "up2" : "down"} />
          <span>{open ? "Show less" : `View all ${n} ${what}`}</span>
        </button>
      </div>
    </>
  );
}

export const StudentLink = ({ id, children }: { id: number; children: ReactNode }) => <Link to={`/student/${id}`}>{children}</Link>;

export const RoleBadge = ({ r }: { r: string }) => {
  const ROLE: Record<string, string> = { student: "Student", faculty: "Faculty", mentor: "Mentor", dept_head: "Department head", academic_head: "Academic head", sales_head: "Sales head", operations: "Operations", admin: "Admin" };
  return <span className={`badge b-r-${r}`}>{ROLE[r] || label(r)}</span>;
};

export const StatusBadge = ({ a }: { a: boolean | number }) => (a ? <span className="badge b-evaluated">Active</span> : <span className="badge">Inactive</span>);

export function BackButton({ children = "Back" }: { children?: ReactNode }) {
  return (
    <a
      className="back"
      href="#"
      onClick={(e) => {
        e.preventDefault();
        history.back();
      }}
    >
      <Icon n="left" />
      {children}
    </a>
  );
}

export const PrintButton = () => (
  <button onClick={() => window.print()}>
    <Icon n="printer" />
    Print / PDF
  </button>
);
