import { createContext, ReactNode, useCallback, useContext, useEffect, useRef, useState } from "react";
import { Icon } from "./Icon";
import { BusyButton, useBusy } from "./ui";

// ------------------------------------------------------------------ toast
type ToastFn = (msg: string, type?: "ok" | "error") => void;
const ToastCtx = createContext<ToastFn>(() => {});
export const useToast = () => useContext(ToastCtx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [t, setT] = useState<{ msg: string; type: string; show: boolean; seq: number }>({ msg: "", type: "ok", show: false, seq: 0 });
  const timer = useRef<ReturnType<typeof setTimeout>>();
  const toast = useCallback<ToastFn>((msg, type = "ok") => {
    // hide first so the slide-in plays again for back-to-back messages
    setT((p) => ({ msg, type, show: false, seq: p.seq + 1 }));
    requestAnimationFrame(() => requestAnimationFrame(() => setT((p) => ({ ...p, show: true }))));
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setT((p) => ({ ...p, show: false })), type === "error" ? 4500 : 3200);
  }, []);
  return (
    <ToastCtx.Provider value={toast}>
      {children}
      <div id="toast" role="status" aria-live="polite" className={t.type + (t.show ? " show" : "")}>
        {t.msg && (
          <>
            <Icon n={t.type === "error" ? "alert" : "check"} />
            <span>{t.msg}</span>
          </>
        )}
      </div>
    </ToastCtx.Provider>
  );
}

// ------------------------------------------------------------------ modal
type Render = (close: () => void) => ReactNode;
type Entry = { id: number; render: Render; size: string };
type ModalApi = { open: (render: Render, size?: "" | "sm") => void; confirm: (title: string, text: string, okLabel: string, onYes: () => Promise<unknown>) => void };
const ModalCtx = createContext<ModalApi>({ open: () => {}, confirm: () => {} });
export const useModal = () => useContext(ModalCtx);

export function anyModalOpen() {
  return !!document.querySelector(".modal-bg");
}

function Frame({ entry, onClose, top }: { entry: Entry; onClose: (id: number) => void; top: boolean }) {
  const ref = useRef<HTMLDivElement>(null);
  const close = useCallback(() => onClose(entry.id), [entry.id, onClose]);
  useEffect(() => {
    const prev = document.activeElement as HTMLElement | null;
    const first = ref.current?.querySelector<HTMLElement>("input:not([type=hidden]):not([disabled]), select, textarea");
    first?.focus();
    return () => {
      prev?.focus?.();
    };
  }, []);
  useEffect(() => {
    if (!top) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") close();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [top, close]);
  return (
    <div className="modal-bg" ref={ref} onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <div className={"modal " + entry.size} role="dialog" aria-modal="true">
        <button type="button" className="modal-x" aria-label="Close" onClick={close}>
          <Icon n="x" />
        </button>
        {entry.render(close)}
      </div>
    </div>
  );
}

function ConfirmBody({ title, text, okLabel, onYes, close }: { title: string; text: string; okLabel: string; onYes: () => Promise<unknown>; close: () => void }) {
  const toast = useToast();
  const [busy, run] = useBusy();
  const yes = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    yes.current?.focus();
  }, []);
  return (
    <>
      <h2>{title}</h2>
      <p className="muted">{text}</p>
      <div className="modal-actions">
        <button onClick={close}>Cancel</button>
        <BusyButton
          ref={yes}
          busy={busy}
          className="danger solid"
          onClick={() =>
            run(async () => {
              try {
                await onYes();
                close();
              } catch (err: any) {
                toast(err.message, "error");
              }
            })
          }
        >
          <Icon n="trash" />
          {okLabel}
        </BusyButton>
      </div>
    </>
  );
}

export function ModalProvider({ children }: { children: ReactNode }) {
  const [list, setList] = useState<Entry[]>([]);
  const seq = useRef(0);
  const onClose = useCallback((id: number) => setList((l) => l.filter((e) => e.id !== id)), []);
  const open = useCallback<ModalApi["open"]>((render, size = "") => {
    setList((l) => [...l, { id: ++seq.current, render, size }]);
  }, []);
  const confirm = useCallback<ModalApi["confirm"]>(
    (title, text, okLabel, onYes) => open((close) => <ConfirmBody title={title} text={text} okLabel={okLabel} onYes={onYes} close={close} />, "sm"),
    [open],
  );
  return (
    <ModalCtx.Provider value={{ open, confirm }}>
      {children}
      {list.map((e, i) => (
        <Frame key={e.id} entry={e} onClose={onClose} top={i === list.length - 1} />
      ))}
    </ModalCtx.Provider>
  );
}
