import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useAuth } from "../auth";
import { Icon, Logo } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BusyButton, PasswordInput, useBusy } from "../components/ui";
import { api, formData, post, takeSignOutReason } from "../lib/api";
import { User } from "../lib/types";

const PW_HINT = "At least 8 characters, with letters and numbers.";

function Hero() {
  const { institute } = useAuth();
  return (
    <div className="login-hero">
      <div className="login-brand">
        <span className="logo-mark">
          <Logo />
        </span>
        <b>{institute.toLowerCase()}</b>
      </div>
      <div className="eyebrow">Assign, evaluate and rank, all live</div>
      <h1>
        AI integrated
        <br />
        Assessment Tracker
      </h1>
      <div className="login-points">
        <span>
          <Icon n="tasks" />
          Assign
        </span>
        <span>
          <Icon n="check" />
          Evaluate
        </span>
        <span>
          <Icon n="trophy" />
          Rank
        </span>
      </div>
    </div>
  );
}

function AuthShell({ title, children }: { title: string; children: ReactNode }) {
  const { institute } = useAuth();
  useEffect(() => {
    document.title = `${title} · ${institute}`;
  }, [title, institute]);
  return (
    <div className="login">
      <Hero />
      <div className="card">{children}</div>
    </div>
  );
}

const DEMOS = [
  ["Academic head", "head@skillage.in", "head123"],
  ["DM dept head", "dm.head@skillage.in", "staff123"],
  ["Mentor", "suresh.mentor@skillage.in", "staff123"],
  ["Faculty", "ravi@skillage.in", "staff123"],
  ["Student", "diya.chopra@student.skillage.in", "student123"],
  ["Admin", "admin@skillage.in", "admin123"],
];

export function Login() {
  const { config, signedIn } = useAuth();
  const toast = useToast();
  const { open } = useModal();
  const [busy, run] = useBusy();
  const form = useRef<HTMLFormElement>(null);
  const [signedOut] = useState(takeSignOutReason);

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const v = formData(e.currentTarget);
    run(async () => {
      try {
        const r = await post<{ user: User }>("/api/login", v);
        await signedIn(r.user, v.password);
      } catch (err: any) {
        toast(err.message, "error");
      }
    });
  };

  return (
    <AuthShell title="Sign in">
      <h2>Welcome back</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Sign in to continue
      </p>
      {signedOut && (
        <p className="signed-out" role="alert">
          {signedOut}
        </p>
      )}
      <form ref={form} onSubmit={submit}>
        <div className="field">
          <label htmlFor="le">Email</label>
          <input id="le" name="email" type="email" required autoComplete="username" placeholder="you@skillage.in" />
        </div>
        <div className="field">
          <label htmlFor="lp">Password</label>
          <PasswordInput id="lp" name="password" required autoComplete="current-password" />
        </div>
        <BusyButton busy={busy} className="primary" style={{ width: "100%" }}>
          Sign in
        </BusyButton>
      </form>
      <div className="center small" hidden={!config.password_reset} style={{ marginTop: 12 }}>
        <a
          href="#"
          onClick={(e) => {
            e.preventDefault();
            const email = (form.current?.elements.namedItem("email") as HTMLInputElement)?.value || "";
            open((close) => <ForgotModal email={email} close={close} />, "sm");
          }}
        >
          Forgot password?
        </a>
      </div>
      <div hidden={!config.demo}>
        <div className="divider">or try a demo account</div>
        <div className="demo">
          {DEMOS.map((d) => (
            <button
              key={d[1]}
              type="button"
              onClick={() => {
                const f = form.current!;
                (f.elements.namedItem("email") as HTMLInputElement).value = d[1];
                (f.elements.namedItem("password") as HTMLInputElement).value = d[2];
                f.requestSubmit();
              }}
            >
              {d[0]}
            </button>
          ))}
        </div>
      </div>
    </AuthShell>
  );
}

function ForgotModal({ email, close }: { email: string; close: () => void }) {
  const toast = useToast();
  const [busy, run] = useBusy();
  return (
    <>
      <h2>Forgot your password?</h2>
      <p className="muted">Enter your email and we'll send you a link to choose a new one. The link works once, for an hour.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          run(async () => {
            try {
              const r = await post("/api/password/forgot", v);
              close();
              toast(r.message);
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label>Email</label>
          <input name="email" type="email" required defaultValue={email} autoComplete="username" />
        </div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="check" />
            Send link
          </BusyButton>
        </div>
      </form>
    </>
  );
}

// first login (or after an admin reset): choose your own password before anything else
export function ForcePassword() {
  const { user, tempPassword, reboot, logout } = useAuth();
  const toast = useToast();
  const [busy, run] = useBusy();
  const r0 = useRef<HTMLInputElement>(null);
  const r1 = useRef<HTMLInputElement>(null);
  useEffect(() => {
    (tempPassword ? r1 : r0).current?.focus();
  }, [tempPassword]);
  return (
    <AuthShell title="Choose a password">
      <h2>Choose your password</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        Hi {user!.name.split(" ")[0]}, please replace the password you were given with one only you know.
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          if (v.new !== v.again) return toast("The two new passwords don't match.", "error");
          run(async () => {
            try {
              await post("/api/me/password", { current: v.current, new: v.new });
              toast("Password saved");
              await reboot();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label htmlFor="fp0">Current (temporary) password</label>
          <PasswordInput ref={r0} id="fp0" name="current" required autoComplete="current-password" defaultValue={tempPassword} />
        </div>
        <div className="field">
          <label htmlFor="fp1">New password</label>
          <PasswordInput ref={r1} id="fp1" name="new" required autoComplete="new-password" />
          <div className="small muted" style={{ marginTop: 4 }}>
            {PW_HINT}
          </div>
        </div>
        <div className="field">
          <label htmlFor="fp2">Repeat new password</label>
          <PasswordInput id="fp2" name="again" required autoComplete="new-password" />
        </div>
        <BusyButton busy={busy} className="primary" style={{ width: "100%" }}>
          <Icon n="check" />
          Save and continue
        </BusyButton>
      </form>
      <div className="divider" />
      <button type="button" className="ghost" style={{ width: "100%" }} onClick={logout}>
        Sign out
      </button>
    </AuthShell>
  );
}

// the link from the reset email: #/reset?token=...
export function Reset() {
  const [sp] = useSearchParams();
  const token = sp.get("token") || "";
  const toast = useToast();
  const nav = useNavigate();
  const { reboot } = useAuth();
  const [busy, run] = useBusy();
  return (
    <AuthShell title="New password">
      <h2>Choose a new password</h2>
      <p className="muted" style={{ marginTop: 0 }}>
        {PW_HINT}
      </p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          if (v.password !== v.again) return toast("The two passwords don't match.", "error");
          run(async () => {
            try {
              await post("/api/password/reset", { token, password: v.password });
              toast("Password saved. Please sign in.");
              await reboot();
              nav("/", { replace: true });
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label>New password</label>
          <PasswordInput name="password" required autoComplete="new-password" />
        </div>
        <div className="field">
          <label>Repeat new password</label>
          <PasswordInput name="again" required autoComplete="new-password" />
        </div>
        <BusyButton busy={busy} className="primary" style={{ width: "100%" }}>
          <Icon n="check" />
          Save new password
        </BusyButton>
      </form>
    </AuthShell>
  );
}

export function ChangePasswordModal({ close }: { close: () => void }) {
  const toast = useToast();
  const [busy, run] = useBusy();
  return (
    <>
      <h2>Change password</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          if (v.new !== v.again) return toast("The two new passwords don't match.", "error");
          run(async () => {
            try {
              await api("/api/me/password", { method: "POST", body: { current: v.current, new: v.new } });
              close();
              toast("Password changed");
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label>Current password</label>
          <PasswordInput name="current" required autoComplete="current-password" />
        </div>
        <div className="field">
          <label>New password</label>
          <PasswordInput name="new" required autoComplete="new-password" />
          <div className="small muted" style={{ marginTop: 4 }}>
            {PW_HINT}
          </div>
        </div>
        <div className="field">
          <label>Repeat new password</label>
          <PasswordInput name="again" required autoComplete="new-password" />
        </div>
        <div className="infobox mb">You'll stay signed in here; other devices are signed out.</div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="check" />
            Change password
          </BusyButton>
        </div>
      </form>
    </>
  );
}
