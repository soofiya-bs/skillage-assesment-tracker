import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth, useSession } from "./auth";
import { Icon, Logo } from "./components/Icon";
import { useModal } from "./components/overlay";
import { Skeleton } from "./components/ui";
import { api } from "./lib/api";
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
import { LeadsPage } from "./pages/Leads";
import { GrievancePage, GrievancesPage } from "./pages/Grievances";
import { MyBatchesPage } from "./pages/MyBatches";
import { GroupsPage } from "./pages/Groups";
import { AttendancePage } from "./pages/Attendance";
import { QrScreen, QrSessionPage, ScanPage } from "./pages/QrAttendance";
import { DepartmentsPage } from "./pages/Departments";
import { SuggestionPage, SuggestionsPage } from "./pages/Suggestions";
import { ModulesIndex, ModulesPage, MyModulesPage } from "./pages/Modules";
import { BatchOverviewPage, DepartmentOverviewPage } from "./pages/Overview";
import { Manage } from "./pages/Manage";
import { SettingsPage } from "./pages/Settings";
import { LeavesPage } from "./pages/Leaves";
import { ModuleRatingsPage } from "./pages/ModuleRatings";
import { NotificationsPage, useUnreadNotifications } from "./pages/Notifications";

// Department of Operations sends suggestions; mentors, department heads, the admin and academic head receive them
// who opens the Modules page from the menu: the admin / academic head, department heads and operations
const seesModules = (a: ReturnType<typeof useSession>) => a.isHead || a.isOps || (a.user.role === "dept_head" && !!a.user.department_id);
// leave requests go to the batch mentor; department heads and the academic head can decide too, operations can read them (not the admin)
const seesLeaves = (a: ReturnType<typeof useSession>) => a.user.role === "academic_head" || a.isOps || a.user.role === "mentor" || a.user.role === "dept_head";
// every teaching role takes attendance (by hand or with a QR code); operations can read it; students see their own
const seesAttendance = (a: ReturnType<typeof useSession>) => a.isStaff || a.isOps || a.user.role === "student";
// all suggestions: the admin and operations; mentors and department heads: the ones sent to them
const hasSuggestions = (a: ReturnType<typeof useSession>) => a.isOps || a.user.role === "admin" || a.user.role === "mentor" || a.user.role === "dept_head";

type NavItem = [key: string, title: string, icon: string, show: (a: ReturnType<typeof useSession>, extra: { myModules: number }) => boolean];
const NAV: NavItem[] = [
  ["leads", "Leads", "inbox", (a) => a.isSales],
  ["dashboard", "Dashboard", "dashboard", (a) => !a.isSales],
  ["departments", "Departments", "layers", (a) => a.isOps],
  ["my-batches", "My batches", "layers", (a) => a.user.role === "mentor"],
  ["tasks", "Tasks & Evaluation", "tasks", (a) => !a.isSales],
  ["scan", "Scan QR", "eye", (a) => a.user.role === "student"],
  ["attendance", "Attendance", "check", seesAttendance],
  ["leaves", "Leave requests", "calendar", seesLeaves],
  ["leaderboard", "Best Students", "trophy", (a) => !a.isSales],
  ["schedule", "Timetable & Meetings", "calendar", (a) => !a.isSales],
  ["announcements", "Announcements", "megaphone", () => true],
  ["notifications", "Notifications", "bell", (a) => !a.isSales],
  ["refer", "Refer & Earn", "gift", (a) => a.isSales],
  ["my-department", "My department", "dashboard", (a) => a.user.role === "dept_head" && !!a.user.department_id],
  ["modules", "Modules", "layers", seesModules],
  ["my-modules", "My modules", "layers", (_a, x) => x.myModules > 0],
  ["suggestions", "Suggestions", "spark", hasSuggestions],
  ["grievances", "Grievances", "alert", () => true],
  ["reports", "Reports", "chart", (a) => a.isStaff || a.isOps],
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
  const home = s.isSales ? "/leads" : "/dashboard";
  const waiting = useQuery({
    queryKey: ["suggestions-new"],
    queryFn: () => api<{ new: number }>("/api/suggestions/new-count"),
    enabled: hasSuggestions(s) && !s.isOps,
    refetchInterval: 60000,
  });
  const leaves = useQuery({
    queryKey: ["leaves-pending"],
    queryFn: () => api<{ pending: number }>("/api/leaves/pending-count"),
    enabled: seesLeaves(s) && !s.isOps,
    refetchInterval: 60000,
  });
  const notes = useUnreadNotifications(!s.isSales);
  const badge: Record<string, number | undefined> = { suggestions: waiting.data?.new, leaves: leaves.data?.pending, notifications: notes.data?.unread };
  // faculty / mentors (and anyone else) who manage modules get "My modules" in the menu
  const myMods = useQuery({ queryKey: ["my-modules"], queryFn: () => api<any[]>("/api/me/modules"), enabled: !s.isSales && u.role !== "student" });
  const extra = { myModules: myMods.data?.length || 0 };
  // a batch report sits under the page each role reaches it from
  const batchHome = s.user.role === "dept_head" ? "my-department" : s.user.role === "mentor" ? "my-batches" : s.isOps ? "departments" : "reports";
  const active = page === "batch" ? batchHome : page === "department" && s.user.role === "dept_head" ? "my-department" : page === "task" || page === "ratings" ? "tasks" : page === "student" ? (s.isStaff || s.isOps ? "reports" : "dashboard") : page === "refer" && !s.isSales ? "dashboard" : page;
  useEffect(() => {
    const n = NAV.find((x) => x[0] === active);
    document.title = (n ? n[1] + " · " : "") + s.institute;
  }, [active, s.institute]);
  // phones: the menu is behind a button; it closes on every page change, on a tap outside it and on Esc
  const [menuOpen, setMenuOpen] = useState(false);
  useEffect(() => {
    window.scrollTo(0, 0);
    setMenuOpen(false);
  }, [loc.pathname]);
  useEffect(() => {
    if (!menuOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenuOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen]);
  const current = NAV.find((x) => x[0] === active);
  return (
    <div className="shell">
      <aside className={cls("side", menuOpen && "open")}>
        <Link className="logo" to={home}>
          <span className="logo-mark">
            <Logo />
          </span>
          <div>
            <b>{s.institute.toLowerCase()}</b>
            <small>AI Assessment Tracker</small>
          </div>
        </Link>
        {current && <span className="side-current">{current[1]}</span>}
        <button
          type="button"
          className="menu-btn"
          aria-label={menuOpen ? "Close menu" : "Open menu"}
          aria-expanded={menuOpen}
          aria-controls="side-menu"
          onClick={() => setMenuOpen((v) => !v)}
        >
          <Icon n={menuOpen ? "x" : "menu"} />
        </button>
        <div className="side-menu" id="side-menu">
        <nav className="nav">
          {NAV.filter((n) => n[3](s, extra)).map((n) => (
            <Link key={n[0]} to={n[0] === "modules" && u.role === "dept_head" ? `/modules/${u.department_id}` : n[0] === "my-department" ? `/department/${u.department_id}` : "/" + n[0]} className={cls(active === n[0] && "active")} title={n[1]} aria-current={active === n[0] ? "page" : undefined}>
              <Icon n={n[2]} />
              <span>{n[1]}</span>
              {!!badge[n[0]] && (
                <b className="nav-badge" aria-label={`${badge[n[0]]} new`}>
                  {badge[n[0]]}
                </b>
              )}
            </Link>
          ))}
        </nav>
        <div className="whoami">
          <div className="avatar">{initials(u.name)}</div>
          <div className="who">
            <b>{u.name}</b>
            {u.base_role ? label(u.base_role) + " · " + label(u.role) : s.isOps ? "Department of Operations" : label(u.role)}
            {u.batch_name ? " · " + u.batch_name : ""}
          </div>
          <button title="Change password" aria-label="Change password" onClick={() => open((close) => <ChangePasswordModal close={close} />, "sm")}>
            <Icon n="key" />
          </button>
          <button title="Sign out" aria-label="Sign out" onClick={s.logout}>
            <Icon n="logout" />
          </button>
        </div>
        </div>
      </aside>
      {menuOpen && <div className="menu-backdrop" onClick={() => setMenuOpen(false)} aria-hidden="true" />}
      <main className="main" id="main" key={loc.pathname}>
        <Routes>
          <Route path="/" element={<Navigate to={home} replace />} />
          <Route path="/dashboard" element={s.isSales ? <Navigate to="/leads" replace /> : <Dashboard />} />
          <Route path="/leads" element={s.isSales ? <LeadsPage /> : <Navigate to="/manage/referrals" replace />} />
          <Route path="/tasks" element={<Tasks />} />
          <Route path="/task/:id" element={<TaskPage />} />
          <Route path="/leaderboard" element={<Leaderboard />} />
          <Route path="/schedule" element={<Schedule />} />
          <Route path="/announcements" element={<Announcements />} />
          <Route path="/reports/:kind?" element={<Reports />} />
          <Route path="/student/:id" element={<StudentPage />} />
          <Route path="/assistant" element={<Assistant />} />
          <Route path="/refer" element={<ReferPage />} />
          <Route path="/departments" element={s.isOps ? <DepartmentsPage /> : <Navigate to={home} replace />} />
          <Route path="/my-batches" element={<MyBatchesPage />} />
          <Route path="/modules" element={<ModulesIndex />} />
          <Route path="/modules/:id" element={<ModulesPage />} />
          <Route path="/my-modules" element={<MyModulesPage />} />
          <Route path="/department/:id" element={<DepartmentOverviewPage />} />
          <Route path="/batch/:id" element={<BatchOverviewPage />} />
          <Route path="/batch/:id/groups" element={<GroupsPage />} />
          <Route path="/attendance" element={seesAttendance(s) ? <AttendancePage /> : <Navigate to={home} replace />} />
          <Route path="/attendance/session/:id" element={s.isStaff || s.isOps ? <QrSessionPage /> : <Navigate to={home} replace />} />
          <Route path="/attendance/session/:id/screen" element={s.isStaff ? <QrScreen /> : <Navigate to={home} replace />} />
          <Route path="/scan/:code?" element={<ScanPage />} />
          <Route path="/ratings/:id?" element={s.isStaff || s.isOps ? <ModuleRatingsPage /> : <Navigate to={home} replace />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="/leaves" element={seesLeaves(s) ? <LeavesPage /> : <Navigate to={home} replace />} />
          <Route path="/suggestions" element={hasSuggestions(s) ? <SuggestionsPage /> : <Navigate to={home} replace />} />
          <Route path="/suggestions/:id" element={hasSuggestions(s) ? <SuggestionPage /> : <Navigate to={home} replace />} />
          <Route path="/grievances" element={<GrievancesPage />} />
          <Route path="/grievances/:id" element={<GrievancePage />} />
          <Route path="/manage/:tab?" element={s.isHead ? <Manage /> : <Navigate to={home} replace />} />
          <Route path="/settings" element={s.isHead ? <SettingsPage /> : <Navigate to={home} replace />} />
          <Route path="*" element={<Navigate to={home} replace />} />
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
