import { useEffect } from "react";
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth, useSession } from "./auth";
import { Icon, Logo } from "./components/Icon";
import { useModal } from "./components/overlay";
import { Skeleton } from "./components/ui";
import { cls, initials, label } from "./lib/format";
import { ChangePasswordModal, ForcePassword, Login, Reset } from "./pages/Auth";
import { Dashboard } from "./pages/Dashboard";
import { StudentPage } from "./pages/Student";
import { TaskPage, Tasks } from "./pages/Tasks";
import { Leaderboard } from "./pages/Leaderboard";
import { Schedule } from "./pages/Schedule";
import { Announcements } from "./pages/Announcements";
import { Reports } from "./pages/Reports";
import { Assistant } from "./pages/Assistant";
import { ReferPage } from "./pages/Refer";
import { Manage } from "./pages/Manage";
import { SettingsPage } from "./pages/Settings";

type NavItem = [key: string, title: string, icon: string, show: (a: ReturnType<typeof useSession>) => boolean];
const NAV: NavItem[] = [
  ["dashboard", "Dashboard", "dashboard", () => true],
  ["tasks", "Tasks & Evaluation", "tasks", () => true],
  ["leaderboard", "Best Students", "trophy", () => true],
  ["schedule", "Timetable & Meetings", "calendar", () => true],
  ["announcements", "Announcements", "megaphone", () => true],
  ["reports", "Reports", "chart", (a) => a.isStaff],
  ["assistant", "Ask (Voice)", "mic", (a) => a.canAsk],
  ["manage", "Manage", "users", (a) => a.isHead],
  ["settings", "Settings", "settings", (a) => a.isHead],
];

function Shell() {
  const s = useSession();
  const { user: u } = s;
  const { open } = useModal();
  const loc = useLocation();
  const page = loc.pathname.replace(/^\//, "").split("/")[0];
  const active = page === "task" ? "tasks" : page === "student" ? (s.isStaff ? "reports" : "dashboard") : page === "refer" ? "dashboard" : page;
  useEffect(() => {
    const n = NAV.find((x) => x[0] === active);
    document.title = (n ? n[1] + " · " : "") + s.institute;
  }, [active, s.institute]);
  useEffect(() => {
    window.scrollTo(0, 0);
  }, [loc.pathname]);
  return (
    <div className="shell">
      <aside className="side">
        <Link className="logo" to="/dashboard">
          <span className="logo-mark">
            <Logo />
          </span>
          <div>
            <b>{s.institute.toLowerCase()}</b>
            <small>AI Assessment Tracker</small>
          </div>
        </Link>
        <nav className="nav">
          {NAV.filter((n) => n[3](s)).map((n) => (
            <Link key={n[0]} to={"/" + n[0]} className={cls(active === n[0] && "active")} title={n[1]} aria-current={active === n[0] ? "page" : undefined}>
              <Icon n={n[2]} />
              <span>{n[1]}</span>
            </Link>
          ))}
        </nav>
        <div className="whoami">
          <div className="avatar">{initials(u.name)}</div>
          <div className="who">
            <b>{u.name}</b>
            {label(u.role)}
            {u.batch_name ? " · " + u.batch_name : ""}
          </div>
          <button title="Change password" aria-label="Change password" onClick={() => open((close) => <ChangePasswordModal close={close} />, "sm")}>
            <Icon n="key" />
          </button>
          <button title="Sign out" aria-label="Sign out" onClick={s.logout}>
            <Icon n="logout" />
          </button>
        </div>
      </aside>
      <main className="main" id="main" key={loc.pathname}>
        <Routes>
          <Route path="/" element={<Navigate to="/dashboard" replace />} />
          <Route path="/dashboard" element={<Dashboard />} />
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/task/:id" element={<TaskPage />} />
          <Route path="/leaderboard" element={<Leaderboard />} />
          <Route path="/schedule" element={<Schedule />} />
          <Route path="/announcements" element={<Announcements />} />
          <Route path="/reports/:kind?" element={<Reports />} />
          <Route path="/student/:id" element={<StudentPage />} />
          <Route path="/assistant" element={<Assistant />} />
          <Route path="/refer" element={<ReferPage />} />
          <Route path="/manage/:tab?" element={<Manage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Dashboard />} />
        </Routes>
      </main>
    </div>
  );
}

export function App() {
  const a = useAuth();
  const loc = useLocation();
  if (loc.pathname.startsWith("/reset")) return <Reset />;
  if (a.user === undefined) return null;
  if (!a.user) return <Login />;
  if (a.user.must_change_password) return <ForcePassword />;
  if (a.metaError) return <Login />;
  if (!a.meta)
    return (
      <div className="shell">
        <main className="main">
          <Skeleton />
        </main>
      </div>
    );
  return <Shell />;
}
