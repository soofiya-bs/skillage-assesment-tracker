/* Skillage Assessment Tracker - single page app (no build step, no libraries). */
(() => {
  "use strict";
  const S = { user: null, meta: null, config: {} };
  try { localStorage.removeItem("sk_token"); } catch (e) { /* older versions kept the login token here */ }
  const cookie = (n) => decodeURIComponent((document.cookie.split("; ").find((c) => c.startsWith(n + "=")) || "").split("=").slice(1).join("="));

  // ------------------------------------------------------------ helpers
  const $ = (sel, el = document) => el.querySelector(sel);
  const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
  const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const num = (v, d = 1) => (v === null || v === undefined ? "–" : Number(v).toFixed(d).replace(/\.0+$/, ""));
  const pct = (v) => (v === null || v === undefined ? "–" : num(v) + "%");
  const label = (s) => String(s || "").replace(/_/g, " ");
  const badge = (s, txt) => `<span class="badge b-${esc(s)}">${esc(txt || label(s))}</span>`;
  const fmtDate = (s) => (s ? new Date(s.replace(" ", "T")).toLocaleDateString("en-IN", { day: "numeric", month: "short" }) : "–");
  const fmtDT = (s) => (s ? new Date(s.replace(" ", "T")).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }) : "–");
  const time = (s) => (s ? s.slice(11, 16) : "");
  const isStaff = () => ["admin", "academic_head", "dept_head", "mentor", "faculty"].includes(S.user?.role);
  const isHead = () => ["admin", "academic_head"].includes(S.user?.role);
  const canAsk = () => ["admin", "academic_head", "dept_head", "mentor"].includes(S.user?.role);
  const ymd = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  const bar = (v, cls = "") => `<div class="bar ${cls}"><i style="width:${Math.max(0, Math.min(100, v || 0))}%"></i></div>`;

  // stroke icons (24px grid)
  const ICONS = {
    dashboard: '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/><rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>',
    tasks: '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1M9 12l2 2 4-4M9 17h6"/>',
    trophy: '<path d="M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0V4zM7 6H4v2a3 3 0 0 0 3 3M17 6h3v2a3 3 0 0 1-3 3"/>',
    calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M3 10h18M8 3v4M16 3v4"/>',
    megaphone: '<path d="M3 11v2a1 1 0 0 0 1 1h3l6 4V6L7 10H4a1 1 0 0 0-1 1zM17 9a4 4 0 0 1 0 6M7 14l1 5h2"/>',
    chart: '<path d="M4 20V4M4 20h16M8 16v-5M12 16V8M16 16v-3"/>',
    mic: '<rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v3"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1z"/>',
    shield: '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z"/><path d="M9 12l2 2 4-4"/>',
    key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3M14 9l2 2"/>',
    logout: '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 17l5-5-5-5M15 12H3"/>',
    users: '<circle cx="9" cy="8" r="4"/><path d="M2 21a7 7 0 0 1 14 0M16 4a4 4 0 0 1 0 8M22 21a7 7 0 0 0-4-6.3"/>',
    layers: '<path d="M12 3l9 5-9 5-9-5 9-5zM3 13l9 5 9-5"/>',
    activity: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    alert: '<path d="M12 3l10 18H2L12 3zM12 10v4M12 17.5v.5"/>',
    gauge: '<path d="M4 18a9 9 0 1 1 16 0M12 13l4-4"/><circle cx="12" cy="14" r="1.5"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    download: '<path d="M12 4v11M7 10l5 5 5-5M4 20h16"/>',
    printer: '<path d="M7 9V3h10v6M7 17H5a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2"/><rect x="7" y="14" width="10" height="7" rx="1"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    check: '<path d="M5 12l5 5 9-10"/>',
    left: '<path d="M15 6l-6 6 6 6"/>',
    down: '<path d="M6 9l6 6 6-6"/>',
    up2: '<path d="M6 15l6-6 6 6"/>',
    right: '<path d="M9 6l6 6-6 6"/>',
    bolt: '<path d="M13 2L4 14h7l-1 8 9-12h-7l1-8z"/>',
    trash: '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>',
    inbox: '<path d="M3 13l3-8h12l3 8v6H3v-6zM3 13h5l1 3h6l1-3h5"/>',
    cap: '<path d="M2 9l10-5 10 5-10 5L2 9zM6 11v5c3 2 9 2 12 0v-5M22 9v6"/>',
    badge: '<circle cx="12" cy="9" r="6"/><path d="M8.5 14L7 22l5-3 5 3-1.5-8"/>',
    up: '<path d="M4 17l6-6 4 4 6-7M14 8h6v6"/>',
    gift: '<rect x="3" y="8" width="18" height="4" rx="1"/><path d="M5 12v9h14v-9M12 8v13M12 8S10.5 3 7.5 4 9 8 12 8zM12 8s1.5-5 4.5-4S15 8 12 8z"/>',
    spark: '<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5L18 18M6 18l2.5-2.5M15.5 8.5L18 6"/>',
  };
  const icon = (n, cls = "") => `<svg class="i ${cls}" viewBox="0 0 24 24" aria-hidden="true">${ICONS[n] || ""}</svg>`;
  const emptyState = (msg, ic = "inbox") => `<div class="empty">${icon(ic)}${msg}</div>`;
  const initials = (n) => String(n || "?").replace(/^(Dr|Mr|Ms|Mrs|Prof)\.?\s+/i, "").split(/\s+/).map((w) => w[0]).slice(0, 2).join("").toUpperCase();

  function toast(msg, type = "ok") {
    const t = $("#toast");
    t.className = type;
    t.innerHTML = (type === "error" ? icon("alert") : icon("check")) + `<span>${esc(msg)}</span>`;
    void t.offsetWidth; t.classList.add("show");
    clearTimeout(toast._t); toast._t = setTimeout(() => t.classList.remove("show"), type === "error" ? 4500 : 3200);
  }

  // disable a button and show a spinner while an async action runs
  async function busy(btn, fn) {
    if (!btn) return fn();
    if (btn.disabled) return;
    btn.disabled = true; btn.classList.add("busy");
    try { return await fn(); } finally { if (btn.isConnected) { btn.disabled = false; btn.classList.remove("busy"); } }
  }

  function confirmBox(title, text, okLabel, onYes) {
    modal(`<h2>${esc(title)}</h2><p class="muted">${esc(text)}</p>
      <div class="modal-actions"><button id="n">Cancel</button><button class="danger solid" id="y">${icon("trash")}${esc(okLabel)}</button></div>`, (bg, close) => {
      $("#n", bg).onclick = close;
      $("#y", bg).onclick = (e) => busy(e.currentTarget, async () => { try { await onYes(); close(); } catch (err) { toast(err.message, "error"); } });
      $("#y", bg).focus();
    }, "sm");
  }

  async function api(path, opts = {}) {
    const method = opts.method || "GET";
    const headers = { "Content-Type": "application/json" };
    if (method !== "GET") headers["X-CSRF-Token"] = cookie("sk_csrf");  // proves the request came from this page
    const res = await fetch(path, { method, headers, credentials: "same-origin", body: opts.body ? JSON.stringify(opts.body) : undefined });
    const data = await res.json().catch(() => ({}));
    if (res.status === 401 && !opts.quiet401 && !path.startsWith("/api/login")) {
      S.user = S.meta = null; renderLogin(); throw new Error("Please sign in again.");
    }
    if (!res.ok) throw new Error(data.error || "Request failed");
    return data;
  }

  function modal(html, onMount, size = "") {
    const prev = document.activeElement;
    const bg = document.createElement("div");
    bg.className = "modal-bg";
    bg.innerHTML = `<div class="modal ${size}" role="dialog" aria-modal="true"><button type="button" class="modal-x" aria-label="Close">${icon("x")}</button>${html}</div>`;
    const close = () => { bg.remove(); document.removeEventListener("keydown", onKey); prev && prev.focus && prev.focus(); };
    const onKey = (e) => { if (e.key === "Escape") close(); };
    bg.addEventListener("mousedown", (e) => { if (e.target === bg) close(); });
    $(".modal-x", bg).onclick = close;
    document.addEventListener("keydown", onKey);
    document.body.appendChild(bg);
    const first = $("input:not([type=hidden]):not([disabled]), select, textarea", bg);
    first && first.focus();
    onMount && onMount(bg, close);
    return bg;
  }

  function formData(form) {
    const o = {};
    new FormData(form).forEach((v, k) => { o[k] = v; });
    return o;
  }

  // ------------------------------------------------------------ auth
  function logout() {
    api("/api/logout", { method: "POST" }).catch(() => {});
    S.user = S.meta = null;
    renderLogin();
  }

  const PW_HINT = "At least 8 characters, with letters and numbers.";

  function authShell(inner) {
    return `<div class="login"><div class="login-hero">
        <div class="login-brand"><span class="logo-mark">${LOGO}</span><b>skillage</b></div>
        <div class="eyebrow">Assign, evaluate and rank, all live</div>
        <h1>AI integrated<br>Assessment Tracker</h1>
        <div class="login-points"><span>${icon("tasks")}Assign</span><span>${icon("check")}Evaluate</span><span>${icon("trophy")}Rank</span></div>
      </div><div class="card">${inner}</div></div>`;
  }

  // first login (or after an admin reset): choose your own password before anything else
  function renderForcePassword(current = "") {
    document.title = "Choose a password · Skillage";
    $("#app").innerHTML = authShell(`<h2>Choose your password</h2>
      <p class="muted" style="margin-top:0">Hi ${esc(S.user.name.split(" ")[0])}, please replace the password you were given with one only you know.</p>
      <form id="fpf">
        <div class="field"><label for="fp0">Current (temporary) password</label><input id="fp0" name="current" type="password" required autocomplete="current-password" value="${esc(current)}"></div>
        <div class="field"><label for="fp1">New password</label><input id="fp1" name="new" type="password" required autocomplete="new-password"><div class="small muted" style="margin-top:4px">${PW_HINT}</div></div>
        <div class="field"><label for="fp2">Repeat new password</label><input id="fp2" name="again" type="password" required autocomplete="new-password"></div>
        <button class="primary" style="width:100%">${icon("check")}Save and continue</button>
      </form><div class="divider"></div><button type="button" class="ghost" id="fpout" style="width:100%">Sign out</button>`);
    $(current ? "#fp1" : "#fp0").focus();
    $("#fpout").onclick = logout;
    $("#fpf").onsubmit = (e) => {
      e.preventDefault();
      const v = formData(e.target);
      if (v.new !== v.again) return toast("The two new passwords don't match.", "error");
      busy(e.submitter, async () => {
        try { await api("/api/me/password", { method: "POST", body: { current: v.current, new: v.new } }); S.user.must_change_password = false; toast("Password saved"); boot(); }
        catch (err) { toast(err.message, "error"); }
      });
    };
  }

  function changePasswordModal() {
    modal(`<h2>Change password</h2><form id="cpf">
      <div class="field"><label>Current password</label><input name="current" type="password" required autocomplete="current-password"></div>
      <div class="field"><label>New password</label><input name="new" type="password" required autocomplete="new-password"><div class="small muted" style="margin-top:4px">${PW_HINT}</div></div>
      <div class="field"><label>Repeat new password</label><input name="again" type="password" required autocomplete="new-password"></div>
      <div class="infobox mb">You'll stay signed in here; other devices are signed out.</div>
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}Change password</button></div></form>`, (bg, close) => {
      $("#cx", bg).onclick = close;
      $("#cpf", bg).onsubmit = (e) => {
        e.preventDefault();
        const v = formData(e.target);
        if (v.new !== v.again) return toast("The two new passwords don't match.", "error");
        busy(e.submitter, async () => {
          try { await api("/api/me/password", { method: "POST", body: { current: v.current, new: v.new } }); close(); toast("Password changed"); }
          catch (err) { toast(err.message, "error"); }
        });
      };
    }, "sm");
  }

  function forgotModal(email = "") {
    modal(`<h2>Forgot your password?</h2><p class="muted">Enter your email and we'll send you a link to choose a new one. The link works once, for an hour.</p>
      <form id="fgf"><div class="field"><label>Email</label><input name="email" type="email" required value="${esc(email)}" autocomplete="username"></div>
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}Send link</button></div></form>`, (bg, close) => {
      $("#cx", bg).onclick = close;
      $("#fgf", bg).onsubmit = (e) => {
        e.preventDefault();
        busy(e.submitter, async () => {
          try { const r = await api("/api/password/forgot", { method: "POST", body: formData(e.target) }); close(); toast(r.message); }
          catch (err) { toast(err.message, "error"); }
        });
      };
    }, "sm");
  }

  // the link from the reset email: #/reset?token=...
  function renderReset() {
    const token = new URLSearchParams(location.hash.split("?")[1] || "").get("token") || "";
    document.title = "New password · Skillage";
    $("#app").innerHTML = authShell(`<h2>Choose a new password</h2><p class="muted" style="margin-top:0">${PW_HINT}</p>
      <form id="rsf">
        <div class="field"><label>New password</label><input name="password" type="password" required autocomplete="new-password"></div>
        <div class="field"><label>Repeat new password</label><input name="again" type="password" required autocomplete="new-password"></div>
        <button class="primary" style="width:100%">${icon("check")}Save new password</button>
      </form>`);
    $("#rsf").onsubmit = (e) => {
      e.preventDefault();
      const v = formData(e.target);
      if (v.password !== v.again) return toast("The two passwords don't match.", "error");
      busy(e.submitter, async () => {
        try { await api("/api/password/reset", { method: "POST", body: { token, password: v.password } }); toast("Password saved. Please sign in."); location.hash = ""; renderLogin(); }
        catch (err) { toast(err.message, "error"); }
      });
    };
  }

  function renderLogin() {
    const demos = [
      ["Academic head", "head@skillage.in", "head123"], ["DM dept head", "dm.head@skillage.in", "staff123"],
      ["Mentor", "suresh.mentor@skillage.in", "staff123"], ["Faculty", "ravi@skillage.in", "staff123"],
      ["Student", "diya.chopra@student.skillage.in", "student123"], ["Admin", "admin@skillage.in", "admin123"],
    ];
    document.title = "Sign in · Skillage";
    $("#app").innerHTML = `
      <div class="login">
        <div class="login-hero">
          <div class="login-brand"><span class="logo-mark">${LOGO}</span><b>skillage</b></div>
          <div class="eyebrow">Assign, evaluate and rank, all live</div>
          <h1>AI integrated<br>Assessment Tracker</h1>
          <div class="login-points"><span>${icon("tasks")}Assign</span><span>${icon("check")}Evaluate</span><span>${icon("trophy")}Rank</span></div>
        </div>
        <div class="card">
          <h2>Welcome back</h2><p class="muted" style="margin-top:0">Sign in to continue</p>
          <form id="lf">
            <div class="field"><label for="le">Email</label><input id="le" name="email" type="email" required autocomplete="username" placeholder="you@skillage.in"></div>
            <div class="field"><label for="lp">Password</label><input id="lp" name="password" type="password" required autocomplete="current-password"></div>
            <button class="primary" id="lb" style="width:100%">Sign in</button>
          </form>
          <div class="center small" id="forgotBox" hidden style="margin-top:12px"><a href="#" id="forgot">Forgot password?</a></div>
          <div id="demoBox" hidden><div class="divider">or try a demo account</div>
          <div class="demo">${demos.map((d) => `<button type="button" data-e="${d[1]}" data-p="${d[2]}">${d[0]}</button>`).join("")}</div></div>
        </div>
      </div>`;
    const f = $("#lf");
    $$(".demo button").forEach((b) => b.onclick = () => { f.email.value = b.dataset.e; f.password.value = b.dataset.p; f.requestSubmit(); });
    // demo logins only appear where the server allows them (local runs), never on the live site
    fetch("/api/config").then((r) => r.json()).then((c) => {
      S.config = c;
      if ($("#demoBox") && c.demo) $("#demoBox").hidden = false;
      if ($("#forgotBox") && c.password_reset) $("#forgotBox").hidden = false;
    }).catch(() => {});
    $("#forgot").onclick = (e) => { e.preventDefault(); forgotModal(f.email.value); };
    f.onsubmit = (e) => {
      e.preventDefault();
      busy($("#lb"), async () => {
        try {
          const v = formData(f);
          const r = await api("/api/login", { method: "POST", body: v });
          S.user = r.user;
          if (S.user.must_change_password) return renderForcePassword(v.password);
          await boot();
        } catch (err) { toast(err.message, "error"); }
      });
    };
  }

  async function boot() {
    if (location.hash.startsWith("#/reset")) return renderReset();
    try {
      S.user = await api("/api/me", { quiet401: true });
    } catch (e) { return renderLogin(); }
    if (S.user.must_change_password) return renderForcePassword();
    try {
      S.meta = await api("/api/meta");
    } catch (e) { return renderLogin(); }
    if (!location.hash) location.hash = "#/dashboard";
    route();
  }

  // ------------------------------------------------------------ shell
  const NAV = [
    ["dashboard", "Dashboard", "dashboard", () => true],
    ["tasks", "Tasks & Evaluation", "tasks", () => true],
    ["leaderboard", "Best Students", "trophy", () => true],
    ["schedule", "Timetable & Meetings", "calendar", () => true],
    ["announcements", "Announcements", "megaphone", () => true],
    ["reports", "Reports", "chart", isStaff],
    ["assistant", "Ask (Voice)", "mic", canAsk],
    ["manage", "Manage", "users", isHead],
    ["settings", "Settings", "settings", isHead],
  ];
  const LOGO = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 6l6 6-6 6"/><circle cx="17.5" cy="6.5" r="1.6" fill="#fff" stroke="none"/></svg>';
  const SKELETON = `<div class="skel" style="height:56px;margin-bottom:18px"></div><div class="kpis">${'<div class="skel" style="height:72px"></div>'.repeat(4)}</div><div class="skel" style="height:320px"></div>`;

  function shell(active, content) {
    const u = S.user;
    $("#app").innerHTML = `
      <div class="shell">
        <aside class="side">
          <a class="logo" href="#/dashboard"><span class="logo-mark">${LOGO}</span><div><b>skillage</b><small>AI Assessment Tracker</small></div></a>
          <nav class="nav">${NAV.filter((n) => n[3]()).map((n) => `<a href="#/${n[0]}" class="${active === n[0] ? "active" : ""}" title="${n[1]}" ${active === n[0] ? 'aria-current="page"' : ""}>${icon(n[2])}<span>${n[1]}</span></a>`).join("")}</nav>
          <div class="whoami"><div class="avatar">${esc(initials(u.name))}</div>
            <div class="who"><b>${esc(u.name)}</b>${esc(label(u.role))}${u.batch_name ? " · " + esc(u.batch_name) : ""}</div>
            <button id="pw" title="Change password" aria-label="Change password">${icon("key")}</button>
            <button id="lo" title="Sign out" aria-label="Sign out">${icon("logout")}</button></div>
        </aside>
        <main class="main" id="main">${content || SKELETON}</main>
      </div>`;
    $("#lo").onclick = () => logout();
    $("#pw").onclick = () => changePasswordModal();
    const n = NAV.find((x) => x[0] === active);
    document.title = (n ? n[1] + " · " : "") + "Skillage";
    return $("#main");
  }

  // live date / day / time: one timer updates every [data-clock] on screen
  function clockHtml() {
    return `<div class="clock" data-clock aria-label="Current date and time"><div class="ck-ico">${icon("clock")}</div>
      <div><div class="ck-time"></div><div class="ck-date"></div></div></div>`;
  }
  function tickClock() {
    const els = $$("[data-clock]");
    if (!els.length) return;
    const now = new Date();
    const t = now.toLocaleTimeString("en-IN", { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: true }).toUpperCase();
    const day = now.toLocaleDateString("en-IN", { weekday: "long" });
    const date = now.toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" });
    els.forEach((el) => { $(".ck-time", el).textContent = t; $(".ck-date", el).innerHTML = `<b>${day}</b> · ${date}`; });
  }
  setInterval(tickClock, 1000);

  // announcements slide in from the left, pause, and leave to the right, one at a time
  function tickerHtml(list) {
    if (!list || !list.length) return "";
    return `<div class="ticker" id="ticker" role="region" aria-label="Announcements">
      <a class="ticker-label" href="#/announcements">${icon("megaphone")}<span>Announcements</span></a>
      <div class="ticker-track" title="Open announcements"><div class="ticker-item" id="tkItem"></div></div>
      <div class="ticker-nav">${list.length > 1 ? `<button id="tkPrev" aria-label="Previous announcement">${icon("left")}</button><span id="tkCount"></span><button id="tkNext" aria-label="Next announcement">${icon("right")}</button>` : ""}</div>
    </div>`;
  }
  function startTicker(list) {
    const item = $("#tkItem");
    if (!item) return;
    let i = 0;
    const show = () => {
      const a = list[i];
      item.innerHTML = `${a.priority === "high" ? `<span class="badge">Important</span>` : ""}<b>${esc(a.title)}</b><span class="tk-body">${esc(a.body)}</span><span class="tk-meta">${esc(a.author || "")} · ${fmtDT(a.created_at)}</span>`;
      item.style.animation = "none"; void item.offsetWidth; item.style.animation = "";
      const c = $("#tkCount"); if (c) c.textContent = `${i + 1} / ${list.length}`;
    };
    const go = (d) => { i = (i + d + list.length) % list.length; show(); };
    item.addEventListener("animationend", () => go(1));
    $("#tkPrev") && ($("#tkPrev").onclick = () => go(-1));
    $("#tkNext") && ($("#tkNext").onclick = () => go(1));
    $(".ticker-track").onclick = () => { location.hash = "#/announcements"; };
    show();
  }

  const kpi = (ic, l, v, alert = false) => `<div class="kpi ${alert ? "alert" : ""}"><div class="ki">${icon(ic)}</div><div><div class="l">${l}</div><div class="v">${v}</div></div></div>`;

  // ------------------------------------------------------------ router
  async function route() {
    if (location.hash.startsWith("#/reset")) return renderReset();
    if (!S.user) return renderLogin();
    if (S.user.must_change_password) return renderForcePassword();
    const parts = location.hash.replace(/^#\/?/, "").split("?")[0].split("/");
    const [page, arg, arg2] = parts;
    const pages = { dashboard, tasks, task, leaderboard, schedule, announcements, reports, student, assistant: assistantPage, settings, manage, refer: referPage };
    const fn = pages[page] || dashboard;
    const navKey = page === "task" ? "tasks" : page === "student" ? (isStaff() ? "reports" : "dashboard") : page === "refer" ? "dashboard" : page;
    const main = shell(navKey);
    try { await fn(main, arg, arg2); } catch (e) { main.innerHTML = `<div class="card empty">${esc(e.message)}</div>`; }
  }
  window.addEventListener("hashchange", route);

  // ------------------------------------------------------------ dashboard
  function champ(title, s, sub) {
    if (!s) return `<div class="champ empty-champ"><div class="medal">${icon("trophy")}</div><div><div class="t">${esc(title)}</div><div class="muted">Not enough data yet</div></div></div>`;
    return `<div class="champ"><div class="medal">${icon("trophy")}</div><div style="min-width:0"><div class="t">${esc(title)}</div>
      <div class="n"><a href="#/student/${s.id}">${esc(s.name)}</a></div>
      <div class="small muted">${esc(sub || s.batch_name)} · score ${num(s.score)}</div></div></div>`;
  }

  // page numbers for server-side paged lists
  function pagerHtml(total, page, per, what) {
    const pages = Math.max(1, Math.ceil(total / per));
    if (total <= per) return `<div class="pager"><span class="small muted">${total} ${what}</span></div>`;
    const from = (page - 1) * per + 1, to = Math.min(total, page * per);
    return `<div class="pager"><span class="small muted">${from}–${to} of ${total} ${what}</span><span class="spacer"></span>
      <button class="sm" data-page="${page - 1}" ${page <= 1 ? "disabled" : ""} aria-label="Previous page">${icon("left")}</button>
      <span class="small">Page ${page} of ${pages}</span>
      <button class="sm" data-page="${page + 1}" ${page >= pages ? "disabled" : ""} aria-label="Next page">${icon("right")}</button></div>`;
  }
  const debounce = (fn, ms = 300) => { let t; return (...a) => { clearTimeout(t); t = setTimeout(() => fn(...a), ms); }; };

  // long lists sit in a short scrolling panel; "View more" opens the full list on the page
  const scrollMore = (id, n, what) => `<div class="lb-toggle" data-for="${id}" hidden><button class="sm" data-sbmore="${id}" aria-expanded="false">${icon("down")}<span>View all ${n} ${what}</span></button></div>`;
  function fitScrollBox(id) {
    const box = document.getElementById(id), bar = document.querySelector(`.lb-toggle[data-for="${id}"]`);
    if (box && bar) bar.hidden = box.scrollHeight <= box.clientHeight + 4;  // no button when everything already fits
  }
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-sbmore]");
    if (!b) return;
    const box = document.getElementById(b.dataset.sbmore), open = box.classList.toggle("expanded");
    b.setAttribute("aria-expanded", String(open));
    b.dataset.label = b.dataset.label || b.querySelector("span").textContent;
    b.innerHTML = open ? `${icon("up2")}<span>Show less</span>` : `${icon("down")}<span>${b.dataset.label}</span>`;
    if (!open) box.scrollIntoView({ block: "nearest", behavior: "smooth" });
  });

  // collapse: show only the first N ranks, with a "View more" button for the rest
  function lbTable(list, showDept = true, collapse = 0) {
    if (!list.length) return emptyState("No eligible students yet.", "trophy");
    const extra = collapse && list.length > collapse ? list.length - collapse : 0;
    const more = extra ? `<div class="lb-toggle"><button class="sm" data-lbmore aria-expanded="false">${icon("down")}<span>View more · ranks ${collapse + 1}–${list.length}</span></button></div>` : "";
    return `<div class="lbwrap ${extra ? "collapsed" : ""}" data-n="${collapse}" data-total="${list.length}"><div class="tablewrap"><table class="lb"><thead><tr><th>#</th><th>Student</th><th>Batch</th>${showDept ? "<th>Department</th>" : ""}
      <th class="num">Score</th><th class="num">Assign.</th><th class="num">Class act.</th><th class="num">On time</th><th class="num">Trend</th></tr></thead><tbody>
      ${list.map((s, i) => `<tr class="${extra && i >= collapse ? "lb-extra" : ""}"><td><span class="pos p${s.position}">${s.position}</span></td>
        <td><a href="#/student/${s.id}">${esc(s.name)}</a><div class="small muted">${esc(s.roll_no)}</div></td>
        <td>${esc(s.batch_name)} ${badge(s.mode)}</td>${showDept ? `<td>${esc(s.department_name)}</td>` : ""}
        <td class="num"><b>${num(s.score)}</b></td><td class="num">${pct(s.assignment_pct)}</td><td class="num">${pct(s.class_activity_pct)}</td>
        <td class="num">${pct(s.timeliness_pct)}</td><td class="num">${trend(s.trend)}</td></tr>`).join("")}
      </tbody></table></div>${more}</div>`;
  }
  document.addEventListener("click", (e) => {
    if (e.target.closest("[data-print]")) { window.print(); }
    if (e.target.closest("[data-back]")) { e.preventDefault(); history.back(); }
  });

  // one listener for every ranking table's View more / Show less button
  document.addEventListener("click", (e) => {
    const b = e.target.closest("[data-lbmore]");
    if (!b) return;
    const w = b.closest(".lbwrap"), open = w.classList.toggle("collapsed") === false;
    b.setAttribute("aria-expanded", String(open));
    b.innerHTML = open ? `${icon("up2")}<span>Show top ${w.dataset.n} only</span>` : `${icon("down")}<span>View more · ranks ${+w.dataset.n + 1}–${w.dataset.total}</span>`;
  });
  const trend = (t) => (t === null || t === undefined ? "–" : t >= 3 ? `<span style="color:var(--ok)">▲ ${num(t, 0)}</span>` : t <= -3 ? `<span style="color:var(--danger)">▼ ${num(Math.abs(t), 0)}</span>` : "●");

  // activities grouped under a date chip per day
  function eventsList(evs) {
    if (!evs.length) return emptyState("No activities scheduled in the next 7 days.", "calendar");
    const groups = {};
    evs.forEach((e) => (groups[e.start_at.slice(0, 10)] ||= []).push(e));
    const today = ymd(new Date()), tm = new Date(); tm.setDate(tm.getDate() + 1);
    const tomorrow = ymd(tm);
    return `<div class="agenda">${Object.entries(groups).map(([day, items]) => {
      const d = new Date(day + "T00:00");
      const name = day === today ? "Today" : day === tomorrow ? "Tomorrow" : d.toLocaleDateString("en-IN", { weekday: "long" });
      return `<div class="evday ${day === today ? "is-today" : ""}">
        <div class="evday-h"><span class="evdate"><b>${d.getDate()}</b>${d.toLocaleDateString("en-IN", { month: "short" })}</span>
          <div><div class="t">${name}</div><div class="small muted">${items.length} ${items.length === 1 ? "activity" : "activities"}</div></div></div>
        ${items.map((e) => `<div class="ev ${esc(e.kind)}"><div class="ev-time">${time(e.start_at)}–${time(e.end_at)}</div>
          <div><b>${esc(e.title)}</b> ${badge(e.kind)}<div class="muted">${[e.batch_name, e.host_name, e.location].filter(Boolean).map(esc).join(" · ")}</div></div></div>`).join("")}
      </div>`;
    }).join("")}</div>`;
  }

  async function dashboard(main) {
    const d = await api("/api/dashboard");
    S.dashSig = dashSig(d);  // the auto-refresh compares against this
    if (S.user.role === "student") return studentDashboard(main, d);
    if (S.user.role === "admin") return adminDashboard(main, d);
    const st = d.stats, b = d.best;
    const h = new Date().getHours();
    const greet = "Good " + (h < 12 ? "morning" : h < 17 ? "afternoon" : "evening");
    const fac = S.user.role === "faculty";
    main.innerHTML = `
      ${tickerHtml(d.announcements)}
      <div class="head"><div>${fac
        ? `<h1>${greet}, ${esc(S.user.name)}</h1><div class="eyebrow" style="font-size:15px">It's your space</div>`
        : `<div class="eyebrow">${greet}</div><h1>${esc(S.user.name.replace(/^(Dr|Mr|Ms|Mrs|Prof)\.?\s+/i, "").split(" ")[0])}'s dashboard</h1>`}
        <div class="muted"><span class="live-dot"></span>Live data. Reports update the moment a score is entered.</div></div>
        <div class="head-actions">${clockHtml()}${canAsk() ? `<a class="btn primary" href="#/assistant">${icon("mic")}Ask about a student</a>` : ""}</div></div>
      <div class="kpis">
        ${kpi("users", fac ? "Students in my batches" : "Students", st.students)}
        ${kpi("layers", fac ? "My batches" : "Batches", st.batches)}
        ${kpi("activity", fac ? "My activities (7 days)" : "Activities (7 days)", `${st.activities_week} <span class="small muted">/ ${st.activities}</span>`)}
        ${kpi("tasks", ["faculty", "mentor"].includes(S.user.role) ? "My pending evaluations" : "Pending evaluations", st.pending_evaluations, st.pending_evaluations > 0)}
        ${kpi("gauge", "Average score", num(st.avg_score))}
        ${kpi("alert", "Students at risk", st.at_risk, st.at_risk > 0)}
      </div>
      <div class="grid g3 mb">
        ${champ("Best student · Skillage", b.skillage, b.skillage && b.skillage.department_name)}
        ${champ("Best online student", b.online)}
        ${champ("Best offline student", b.offline)}
      </div>
      <div class="grid g-21">
        <div class="grid" style="align-content:start">
          <div class="card"><div class="card-h"><h2>${icon("trophy")}Top 10 across ${esc(S.meta.settings.institute_name || "Skillage")}</h2><span class="spacer"></span><a href="#/leaderboard">All rankings →</a></div>${lbTable(d.leaderboard, true, 3)}</div>
          <div class="grid g2">
            <div class="card"><div class="card-h"><h2>${icon("cap")}Best per department</h2></div>${b.departments.map((x) => `<div class="list-row"><div class="grow">${esc(x.department_name)}</div>${x.student ? `<a href="#/student/${x.student.id}">${esc(x.student.name)}</a><b>${num(x.student.score)}</b>` : '<span class="muted">–</span>'}</div>`).join("")}</div>
            <div class="card"><div class="card-h"><h2>${icon("layers")}Best per batch</h2></div>${b.batches.map((x) => `<div class="list-row"><div class="grow">${esc(x.batch_name)} ${badge(x.mode)}</div>${x.student ? `<a href="#/student/${x.student.id}">${esc(x.student.name)}</a><b>${num(x.student.score)}</b>` : '<span class="muted">–</span>'}</div>`).join("")}</div>
          </div>
        </div>
        <div class="grid" style="align-content:start"><div id="referSlot"></div>
        <div class="card"><div class="card-h"><h2>${icon("calendar")}Next 7 days activities</h2><span class="spacer"></span><a href="#/schedule">${fac ? "Full timetable" : "Timetable"} →</a></div>
          ${fac ? `<div class="small muted" style="margin:-6px 0 12px">Your classes, plus staff meetings and events</div>` : ""}${eventsList(d.upcoming)}</div></div>
      </div>`;
    tickClock(); startTicker(d.announcements); mountRefer($("#referSlot"));
  }

  function scoreRing(v) {
    const c = v >= 85 ? "#12876f" : v >= 70 ? "#2563a8" : v >= 45 ? "#c2620a" : "#c0392b";
    return `<div class="ring" style="background:conic-gradient(${c} ${(v || 0) * 3.6}deg,#f0ece0 0)"><div><div><b>${num(v, 0)}</b><span class="small muted">/ 100</span></div></div></div>`;
  }

  function studentDashboard(main, d) {
    const m = d.me;
    const pending = m.tasks.filter((t) => t.status === "pending");
    main.innerHTML = `
      ${tickerHtml(d.announcements)}
      <div class="head"><div><div class="eyebrow">Welcome back</div><h1>Hi ${esc(S.user.name.split(" ")[0])}</h1><div class="muted">${esc(m.batch_name)} · ${esc(m.department_name)} · ${badge(m.mode)}</div></div>
        <div class="head-actions">${clockHtml()}</div></div>
      <div class="grid g-21">
        <div class="grid" style="align-content:start">
          ${profileCard(m)}
          <div class="card"><div class="card-h"><h2>${icon("tasks")}To do</h2><span class="badge ${pending.length ? "b-pending" : "b-evaluated"}">${pending.length} pending</span><span class="spacer"></span><a href="#/tasks">All tasks →</a></div>
            ${pending.length ? `<div class="tablewrap"><table><tbody>${pending.map((t) => `<tr><td><a href="#/task/${t.task_id}">${esc(t.title)}</a></td><td class="muted">due ${fmtDT(t.due_date)}</td><td class="num"><a class="btn" href="#/task/${t.task_id}">Submit</a></td></tr>`).join("")}</tbody></table></div>` : emptyState("All caught up. Nice work!", "check")}</div>
        </div>
        <div class="grid" style="align-content:start"><div id="referSlot"></div>
        <div class="card"><div class="card-h"><h2>${icon("calendar")}Next 7 days activities</h2></div>${eventsList(d.upcoming)}</div></div>
      </div>`;
    tickClock(); startTicker(d.announcements); mountRefer($("#referSlot"));
  }

  function profileCard(m) {
    const cats = Object.entries(m.categories || {}).sort((a, b) => b[1] - a[1]);
    return `<div class="card"><div class="row" style="gap:20px;align-items:flex-start">
        ${scoreRing(m.composite)}
        <div style="flex:1;min-width:220px">
          <div class="row">${badge(m.band)} ${m.eligible ? "" : '<span class="small muted">Not yet eligible for ranking</span>'}</div>
          <div class="kpis" style="margin:10px 0 0;grid-template-columns:repeat(auto-fit,minmax(120px,1fr))">
            <div class="kpi plain"><div class="l">Batch rank</div><div class="v">${m.batch_rank ?? "–"}<span class="small muted"> / ${m.batch_size || ""}</span></div></div>
            <div class="kpi plain"><div class="l">Department rank</div><div class="v">${m.department_rank ?? "–"}</div></div>
            <div class="kpi plain"><div class="l">Skillage rank</div><div class="v">${m.overall_rank ?? "–"}</div></div>
            <div class="kpi plain"><div class="l">30-day trend</div><div class="v" style="font-size:20px">${trend(m.trend)}</div></div>
          </div>
        </div></div>
        <div class="grid g2" style="margin-top:16px">
          <div><h3>Score components</h3>
            <div class="barrow"><span>Assignments</span>${bar(m.assignment_pct)}<b>${pct(m.assignment_pct)}</b></div>
            <div class="barrow"><span>Class activities</span>${bar(m.class_activity_pct, "green")}<b>${pct(m.class_activity_pct)}</b></div>
            <div class="barrow"><span>On-time</span>${bar(m.timeliness_pct)}<b>${pct(m.timeliness_pct)}</b></div>
            <div class="barrow"><span>Completion</span>${bar(m.completion_pct)}<b>${pct(m.completion_pct)}</b></div>
            <div class="small muted">Evaluated ${m.evaluated_tasks} · missed ${m.missed} · absent ${m.absent} · awaiting evaluation ${m.awaiting_evaluation}</div>
          </div>
          <div><h3>By subject</h3>${cats.map(([k, v]) => `<div class="barrow"><span>${esc(k)}</span>${bar(v, v >= 70 ? "green" : "")}<b>${num(v, 0)}</b></div>`).join("") || '<div class="muted">No data</div>'}</div>
        </div></div>`;
  }

  // ------------------------------------------------------------ student page
  async function student(main, id) {
    const m = await api("/api/students/" + id);
    main.innerHTML = `
      <div class="head"><div><a class="back" href="#" data-back>${icon("left")}Back</a><h1>${esc(m.name)}</h1><div class="muted">${esc(m.roll_no)} · ${esc(m.batch_name)} · ${esc(m.department_name)} ${badge(m.mode)}</div></div>
        <div class="row noprint"><button data-print>${icon("printer")}Print / PDF</button></div></div>
      <div class="grid g-21">
        <div class="grid">${profileCard(m)}
          <div class="card"><div class="card-h"><h2>${icon("activity")}All activities</h2><span class="badge">${m.tasks.length}</span></div><div class="tablewrap"><table><thead><tr><th>Activity</th><th>Type</th><th>Given by</th><th>Date</th><th>Status</th><th class="num">Score</th></tr></thead><tbody>
            ${m.tasks.map((t) => `<tr><td>${esc(t.title)}${t.feedback ? `<div class="small muted">“${esc(t.feedback)}”</div>` : ""}</td><td>${badge(t.kind)}</td><td>${esc(t.given_by)}</td>
              <td>${fmtDate(t.assigned_on)}</td><td>${badge(t.status)}${t.kind === "assignment" && t.submitted && !t.on_time ? ' <span class="badge b-missed">late</span>' : ""}</td>
              <td class="num">${t.score !== null ? `${num(t.score)}/${num(t.max_score)}` : "–"}</td></tr>`).join("")}
          </tbody></table></div></div>
        </div>
        <div class="grid" style="align-content:start">
          <div class="card"><div class="card-h"><h2>${icon("users")}Contact</h2></div><div>${esc(m.email)}</div><div>${esc(m.phone || "")}</div>
            ${m.mentor ? `<h3 style="margin-top:14px">Mentor</h3><div>${esc(m.mentor.name)}</div><div class="small muted">${esc(m.mentor.email)} · ${esc(m.mentor.phone || "")}</div>` : ""}</div>
          <div class="card"><div class="card-h"><h2>${icon("spark")}Insights</h2></div>
            <div><b>Strengths:</b> ${m.strengths.length ? m.strengths.map(esc).join(", ") : "–"}</div>
            <div style="margin-top:6px"><b>Needs support:</b> ${m.weaknesses.length ? m.weaknesses.map(esc).join(", ") : "–"}</div>
            <div style="margin-top:6px"><b>Batch percentile:</b> ${num(m.batch_percentile, 0)}</div></div>
          <div class="card"><div class="card-h"><h2>${icon("calendar")}Upcoming activities</h2></div>${eventsList(m.upcoming)}</div>
        </div>
      </div>`;
  }

  // ------------------------------------------------------------ tasks
  const batchOptions = (sel, all = false) => (all ? `<option value="">All batches</option>` : "") +
    S.meta.batches.map((b) => `<option value="${b.id}" ${String(sel) === String(b.id) ? "selected" : ""}>${esc(b.name)} (${b.mode})</option>`).join("");

  function taskRow(t) {
    const needs = t.kind === "assignment" ? t.submitted - t.evaluated : (t.evaluated ? 0 : 1);
    return `<tr><td><a href="#/task/${t.id}">${esc(t.title)}</a></td><td>${badge(t.kind)}</td><td>${esc(t.batch_name)}</td><td>${esc(t.created_by_name)}</td>
      <td>${fmtDate(t.assigned_on)}</td><td>${t.due_date ? fmtDT(t.due_date) : "–"}</td>
      <td class="num">${t.kind === "assignment" ? `${t.submitted}/${t.roster}` : "in class"}</td><td class="num">${t.evaluated}/${t.kind === "assignment" ? t.submitted : t.roster}</td>
      <td>${needs > 0 ? `<a class="btn primary" href="#/task/${t.id}">Evaluate${t.kind === "assignment" ? ` (${needs})` : ""}</a>` : ""}</td></tr>`;
  }

  async function tasks(main) {
    if (S.user.role === "student") return studentTasks(main);
    const qs = new URLSearchParams(location.hash.split("?")[1] || "");
    const params = new URLSearchParams();
    ["batch_id", "kind", "mine"].forEach((k) => qs.get(k) && params.set(k, qs.get(k)));
    params.set("limit", 101);  // one extra tells us whether there are more
    let list = await api("/api/tasks?" + params);
    const hasMore = list.length > 100;
    list = list.slice(0, 100);
    const canCreate = S.user.role !== "student";
    main.innerHTML = `
      <div class="head"><div><h1>${S.user.role === "faculty" ? "My tasks & evaluation" : "Tasks & evaluation"}</h1><div class="muted">${S.user.role === "faculty" ? "Tasks and class activities you have given. " : S.user.role === "mentor" ? "Every task given in your batches, by any teacher. " : ""}Assignments are submitted by students; class activities are scored in class.</div></div>
        ${canCreate ? `<button class="primary" id="newTask">${icon("plus")}New task / activity</button>` : ""}</div>
      <div class="card mb"><div class="filters">
        <select id="fb">${batchOptions(qs.get("batch_id"), true)}</select>
        <select id="fk"><option value="">All types</option><option value="assignment" ${qs.get("kind") === "assignment" ? "selected" : ""}>Assignments</option><option value="class_activity" ${qs.get("kind") === "class_activity" ? "selected" : ""}>Class activities</option></select>
        ${S.user.role === "faculty" ? "" : `<label class="check"><input type="checkbox" id="fm" ${qs.get("mine") ? "checked" : ""}> Only mine</label>`}<span class="spacer"></span><span class="small muted" id="taskCount">${list.length}${hasMore ? "+" : ""} ${list.length === 1 ? "task" : "tasks"}</span>
      </div></div>
      <div class="card"><div class="tablewrap scrollbox" id="taskBox"><table><thead><tr><th>Title</th><th>Type</th><th>Batch</th><th>Given by</th><th>Date</th><th>Due</th><th class="num">Submitted</th><th class="num">Evaluated</th><th></th></tr></thead><tbody id="taskRows">
        ${list.map(taskRow).join("") || `<tr><td colspan="9">${emptyState("No tasks match these filters.", "tasks")}</td></tr>`}
      </tbody></table></div>
      ${hasMore ? `<div class="lb-toggle"><button class="sm" id="moreTasks">${icon("down")}<span>Load 100 more</span></button></div>` : ""}
      ${scrollMore("taskBox", list.length, "tasks")}</div>`;
    fitScrollBox("taskBox");
    let shown = list.length;
    $("#moreTasks") && ($("#moreTasks").onclick = (e) => busy(e.currentTarget, async () => {
      const p = new URLSearchParams(params); p.set("offset", shown); p.set("limit", 101);
      const more = await api("/api/tasks?" + p);
      $("#taskRows").insertAdjacentHTML("beforeend", more.slice(0, 100).map(taskRow).join(""));
      shown += Math.min(100, more.length);
      $("#taskCount").textContent = `${shown} tasks`;
      if (more.length <= 100) e.currentTarget.closest(".lb-toggle").remove();
      fitScrollBox("taskBox");
    }));
    const apply = () => {
      const p = new URLSearchParams();
      if ($("#fb").value) p.set("batch_id", $("#fb").value);
      if ($("#fk").value) p.set("kind", $("#fk").value);
      if ($("#fm") && $("#fm").checked) p.set("mine", "1");
      location.hash = "#/tasks?" + p;
    };
    ["#fb", "#fk", "#fm"].forEach((s) => $(s) && ($(s).onchange = apply));
    $("#newTask") && ($("#newTask").onclick = () => newTaskModal());
  }

  function newTaskModal() {
    modal(`<h2>New task / activity</h2>
      <form id="tf">
        <div class="field"><label>Type</label><div class="seg" id="kseg"><button type="button" class="on" data-k="assignment">Assignment (students submit)</button><button type="button" data-k="class_activity">Class activity (evaluated in class)</button></div></div>
        <input type="hidden" name="kind" value="assignment">
        <div class="field"><label>Title</label><input name="title" required placeholder="e.g. React hooks practice set"></div>
        <div class="form-grid">
          <div class="field"><label>Batch</label><select name="batch_id" required>${batchOptions()}</select></div>
          <div class="field"><label>Subject / category</label><input name="category" list="subj" placeholder="e.g. React"><datalist id="subj"></datalist></div>
          <div class="field"><label>Max score</label><input name="max_score" type="number" min="1" value="10"></div>
          <div class="field"><label>Weight</label><input name="weight" type="number" min="0.5" step="0.5" value="1"></div>
          <div class="field" id="duef"><label>Due date & time</label><input name="due_date" type="datetime-local"></div>
        </div>
        <div class="field"><label>Instructions</label><textarea name="description"></textarea></div>
        <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}Create</button></div>
      </form>`, (bg, close) => {
      const f = $("#tf", bg);
      const subj = () => { $("#subj", bg).innerHTML = [...new Set(S.meta.faculty_batches.filter((x) => String(x.batch_id) === f.batch_id.value).map((x) => x.subject))].map((s) => `<option value="${esc(s)}">`).join(""); };
      subj(); f.batch_id.onchange = subj;
      $$("#kseg button", bg).forEach((b) => b.onclick = () => {
        $$("#kseg button", bg).forEach((x) => x.classList.toggle("on", x === b));
        f.kind.value = b.dataset.k; $("#duef", bg).style.display = b.dataset.k === "assignment" ? "" : "none";
      });
      $("#cx", bg).onclick = close;
      f.onsubmit = (e) => {
        e.preventDefault();
        busy(e.submitter, async () => {
          try {
            const r = await api("/api/tasks", { method: "POST", body: formData(f) });
            close(); toast("Task created"); location.hash = "#/task/" + r.id;
          } catch (err) { toast(err.message, "error"); }
        });
      };
    });
  }

  async function task(main, id) {
    const t = await api("/api/tasks/" + id);
    if (S.user.role === "student") return studentTask(main, t);
    const isA = t.kind === "assignment";
    const done = t.roster.filter((r) => r.score !== null).length;
    main.innerHTML = `
      <div class="head"><div><a class="back" href="#/tasks">${icon("left")}Tasks</a><h1>${esc(t.title)}</h1>
        <div class="muted">${badge(t.kind)} ${esc(t.batch_name)} · by ${esc(t.created_by_name)} · max ${num(t.max_score)} · weight ${num(t.weight)}${t.due_date ? " · due " + fmtDT(t.due_date) : ""}</div></div>
        <div class="row">${(t.created_by === S.user.id || isHead()) ? `<button class="danger" id="del">${icon("trash")}Delete</button>` : ""}</div></div>
      ${t.description ? `<div class="card mb">${esc(t.description)}</div>` : ""}
      <div class="card">
        <div class="card-h"><h2>${icon(isA ? "inbox" : "tasks")}${isA ? "Submissions" : "Record in-class scores"}</h2><span class="badge ${done === t.roster.length ? "b-evaluated" : "b-pending"}">${done}/${t.roster.length} evaluated</span><span class="spacer"></span>
          ${!isA ? `<button id="fill">Fill blanks with full marks</button>` : ""}<button class="primary" id="save">${icon("check")}Save evaluations</button></div>
        ${!isA ? `<div class="infobox mb">Leave a student blank if absent; once any score is saved, blanks count as 0 (absent).</div>` : ""}
        <div class="tablewrap"><table><thead><tr><th>Student</th>${isA ? "<th>Submission</th><th>Submitted</th>" : ""}<th>Score / ${num(t.max_score)}</th><th>Feedback</th></tr></thead><tbody>
        ${t.roster.map((r) => {
          const can = !isA || r.submitted_at;
          const late = isA && r.submitted_at && t.due_date && r.submitted_at > t.due_date;
          return `<tr data-s="${r.student_id}"><td><a href="#/student/${r.student_id}">${esc(r.name)}</a><div class="small muted">${esc(r.roll_no)}</div></td>
            ${isA ? `<td>${r.submitted_at ? `${r.link ? `<a href="${esc(r.link)}" target="_blank" rel="noopener">Open link</a> ` : ""}<span class="small">${esc((r.content || "").slice(0, 80))}</span>` : '<span class="muted">Not submitted</span>'}</td>
                     <td>${r.submitted_at ? fmtDT(r.submitted_at) + (late ? ' <span class="badge b-missed">late</span>' : "") : "–"}</td>` : ""}
            <td><input class="score" type="number" step="0.5" min="0" max="${t.max_score}" value="${r.score ?? ""}" ${can ? "" : "disabled"}></td>
            <td><input class="fb" value="${esc(r.feedback || "")}" ${can ? "" : "disabled"} placeholder="optional"></td></tr>`;
        }).join("")}</tbody></table></div></div>`;
    $("#save").onclick = (ev) => busy(ev.currentTarget, async () => {
      const grades = $$("tr[data-s]").map((tr) => ({ student_id: +tr.dataset.s, score: $(".score", tr).value, feedback: $(".fb", tr).value })).filter((g) => g.score !== "");
      if (!grades.length) return toast("Enter at least one score first.", "error");
      const bad = grades.find((g) => +g.score < 0 || +g.score > t.max_score);
      if (bad) return toast(`Scores must be between 0 and ${num(t.max_score)}.`, "error");
      try { const r = await api(`/api/tasks/${id}/evaluate`, { method: "POST", body: { grades } }); toast(`Saved ${r.evaluated} evaluations. Rankings and reports are updated.`); route(); } catch (e) { toast(e.message, "error"); }
    });
    $("#fill") && ($("#fill").onclick = () => $$(".score").forEach((i) => { if (i.value === "") i.value = t.max_score; }));
    $("#del") && ($("#del").onclick = () => confirmBox("Delete this task?", "All submissions and scores for it will be removed. This cannot be undone.", "Delete task",
      async () => { await api("/api/tasks/" + id, { method: "DELETE" }); toast("Task deleted"); location.hash = "#/tasks"; }));
  }

  async function studentTasks(main) {
    const list = await api("/api/tasks");
    const status = (t) => t.kind === "class_activity" ? (t.my_score !== null ? "evaluated" : t.evaluated ? "absent" : "not_yet_held")
      : t.my_score !== null ? "evaluated" : t.my_submitted_at ? "awaiting_evaluation" : (t.due_date && t.due_date < new Date().toISOString().replace("T", " ") ? "missed" : "pending");
    main.innerHTML = `<div class="head"><div><h1>My tasks</h1><div class="muted">${esc(S.user.batch_name)} · ${list.length} tasks</div></div></div>
      <div class="card"><div class="tablewrap scrollbox" id="taskBox"><table><thead><tr><th>Title</th><th>Type</th><th>Given by</th><th>Due</th><th>Status</th><th class="num">Score</th></tr></thead><tbody>
      ${list.map((t) => `<tr><td><a href="#/task/${t.id}">${esc(t.title)}</a></td><td>${badge(t.kind)}</td><td>${esc(t.created_by_name)}</td><td>${t.due_date ? fmtDT(t.due_date) : "in class"}</td>
        <td>${badge(status(t))}</td><td class="num">${t.my_score !== null ? `${num(t.my_score)}/${num(t.max_score)}` : "–"}</td></tr>`).join("") || `<tr><td colspan="6">${emptyState("No tasks yet.", "tasks")}</td></tr>`}
      </tbody></table></div>${scrollMore("taskBox", list.length, "tasks")}</div>`;
    fitScrollBox("taskBox");
  }

  function studentTask(main, t) {
    const my = t.my || {};
    const closed = my.score !== null && my.score !== undefined;
    main.innerHTML = `<div class="head"><div><a class="back" href="#/tasks">${icon("left")}My tasks</a><h1>${esc(t.title)}</h1>
      <div class="muted">${badge(t.kind)} by ${esc(t.created_by_name)} · max ${num(t.max_score)}${t.due_date ? " · due " + fmtDT(t.due_date) : ""}</div></div></div>
      ${t.description ? `<div class="card mb">${esc(t.description)}</div>` : ""}
      ${closed ? `<div class="card mb"><h2>Result: ${num(my.score)} / ${num(t.max_score)}</h2>${my.feedback ? `<div>“${esc(my.feedback)}”</div>` : ""}</div>` : ""}
      ${t.kind === "class_activity" ? `<div class="card">This activity is conducted and evaluated in class. Nothing to submit.</div>` :
        closed ? "" : `<div class="card"><h2>${my.submitted_at ? "Update your submission" : "Submit your work"}</h2>
        ${my.submitted_at ? `<div class="small muted mb">Last submitted ${fmtDT(my.submitted_at)}</div>` : ""}
        <form id="sf"><div class="field"><label>Answer / notes</label><textarea name="content">${esc(my.content || "")}</textarea></div>
        <div class="field"><label>Link (GitHub, Drive, etc.)</label><input name="link" type="url" value="${esc(my.link || "")}" placeholder="https://"></div>
        <button class="primary">${icon("check")}Submit</button></form></div>`}`;
    const f = $("#sf");
    if (f) f.onsubmit = (e) => {
      e.preventDefault();
      const v = formData(f);
      if (!v.content.trim() && !v.link.trim()) return toast("Add an answer or a link before submitting.", "error");
      busy(e.submitter, async () => {
        try { const r = await api(`/api/tasks/${t.id}/submit`, { method: "POST", body: v }); toast(r.late ? "Submitted (after the deadline)" : "Submitted on time"); route(); } catch (err) { toast(err.message, "error"); }
      });
    };
  }

  // ------------------------------------------------------------ leaderboard
  async function leaderboard(main) {
    const qs = new URLSearchParams(location.hash.split("?")[1] || "");
    const scope = qs.get("scope") || "skillage", id = qs.get("id") || "", mode = qs.get("mode") || "";
    const p = new URLSearchParams({ scope, limit: 50 });
    if (id) p.set("id", id); if (mode) p.set("mode", mode);
    const needsId = scope !== "skillage" && !id;
    const [list, best] = await Promise.all([needsId ? [] : api("/api/leaderboard?" + p), api("/api/best")]);
    const opts = scope === "department" ? S.meta.departments.map((d) => `<option value="${d.id}" ${String(d.id) === id ? "selected" : ""}>${esc(d.name)}</option>`).join("")
      : scope === "batch" ? batchOptions(id) : "";
    main.innerHTML = `
      <div class="head"><div><h1>Best students</h1><div class="muted">Department and Skillage rankings use a fairness-adjusted score (absolute score blended with rank inside own batch).</div></div></div>
      <div class="grid g3 mb">${champ("Skillage champion", best.skillage, best.skillage && best.skillage.department_name)}${champ("Online champion", best.online)}${champ("Offline champion", best.offline)}</div>
      <div class="tabs">${[["skillage", "Whole Skillage"], ["department", "By department"], ["batch", "By batch"]].map(([k, l]) => `<a href="#/leaderboard?scope=${k}" class="${scope === k ? "active" : ""}">${l}</a>`).join("")}</div>
      <div class="card mb"><div class="filters">
        ${scope !== "skillage" ? `<select id="sid"><option value="">Choose…</option>${opts}</select>` : ""}
        ${scope !== "batch" ? `<div class="seg">${[["", "All"], ["online", "Online"], ["offline", "Offline"]].map(([k, l]) => `<button data-m="${k}" class="${mode === k ? "on" : ""}">${l}</button>`).join("")}</div>` : ""}
        <span class="spacer"></span><span class="small muted">Eligible: ≥ ${num(S.meta.settings.min_closed_tasks, 0)} evaluated activities and ≥ ${num(S.meta.settings.min_completion * 100, 0)}% completion</span>
      </div></div>
      <div class="card">${needsId ? emptyState("Choose a " + scope + " above to see its ranking.", "trophy") : lbTable(list, scope !== "batch")}</div>`;
    const go = (o) => { const n = new URLSearchParams({ scope, ...(id ? { id } : {}), ...(mode ? { mode } : {}), ...o }); [...n.keys()].forEach((k) => !n.get(k) && n.delete(k)); location.hash = "#/leaderboard?" + n; };
    $("#sid") && ($("#sid").onchange = (e) => go({ id: e.target.value }));
    $$(".seg button[data-m]").forEach((b) => b.onclick = () => go({ mode: b.dataset.m }));
  }

  // ------------------------------------------------------------ schedule
  async function schedule(main) {
    const qs = new URLSearchParams(location.hash.split("?")[1] || "");
    const base = qs.get("week") ? new Date(qs.get("week") + "T00:00") : new Date();
    const mon = new Date(base); mon.setDate(base.getDate() - ((base.getDay() + 6) % 7)); mon.setHours(0, 0, 0, 0);
    const end = new Date(mon); end.setDate(mon.getDate() + 7);
    const bid = qs.get("batch_id") || "";
    const p = new URLSearchParams({ from: ymd(mon), to: ymd(end) }); if (bid) p.set("batch_id", bid);
    const evs = await api("/api/events?" + p);
    const sundayEv = (e) => new Date(e.start_at.replace(" ", "T")).getDay() === 0;
    const withSun = evs.some(sundayEv) || S.meta.batches.some((b) => String(b.class_days || "").split(",").includes("6"));
    const days = [...Array(withSun ? 7 : 6)].map((_, i) => { const d = new Date(mon); d.setDate(mon.getDate() + i); return d; });
    const shift = (n) => { const d = new Date(mon); d.setDate(mon.getDate() + n * 7); const q = new URLSearchParams({ week: ymd(d) }); if (bid) q.set("batch_id", bid); location.hash = "#/schedule?" + q; };
    const staff = isStaff(), canGen = ["admin", "academic_head", "dept_head", "mentor"].includes(S.user.role);
    main.innerHTML = `
      <div class="head"><div><h1>Timetable & meetings</h1><div class="muted">Week of ${mon.toLocaleDateString("en-IN", { day: "numeric", month: "long", year: "numeric" })}</div></div>
        <div class="row">${canGen ? `<button id="gen">${icon("bolt")}Auto-generate timetable</button>` : ""}${staff ? `<button class="primary" id="newEv">${icon("plus")}Schedule class / meeting</button>` : ""}</div></div>
      <div class="card mb"><div class="filters"><div class="seg"><button id="prev" aria-label="Previous week">${icon("left")}</button><button id="now">This week</button><button id="next" aria-label="Next week">${icon("right")}</button></div>
        ${S.user.role !== "student" ? `<select id="sb">${batchOptions(bid, true)}</select>` : ""}</div></div>
      <div class="week ${withSun ? "w7" : ""}">${days.map((d) => {
        const key = ymd(d), items = evs.filter((e) => e.start_at.slice(0, 10) === key);
        return `<div class="day ${key === ymd(new Date()) ? "today" : ""}"><h4>${d.toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" })}</h4>
          ${items.map((e) => `<div class="ev ${esc(e.kind)}">${staff && (e.created_by === S.user.id || isHead()) ? `<button class="x" data-del="${e.id}" data-t="${esc(e.title)}" title="Delete" aria-label="Delete">${icon("x")}</button>` : ""}<b>${time(e.start_at)}–${time(e.end_at)} ${esc(e.title)}</b>
            ${e.batch_name ? esc(e.batch_name) : e.department_name ? esc(e.department_name) : "All"}${e.host_name ? " · " + esc(e.host_name) : ""}${e.location ? `<div class="muted">${esc(e.location)}</div>` : ""}</div>`).join("") || '<div class="small muted">Free</div>'}</div>`;
      }).join("")}</div>`;
    $("#prev").onclick = () => shift(-1); $("#next").onclick = () => shift(1); $("#now").onclick = () => { location.hash = "#/schedule" + (bid ? "?batch_id=" + bid : ""); };
    $("#sb") && ($("#sb").onchange = (e) => { const q = new URLSearchParams({ week: ymd(mon) }); if (e.target.value) q.set("batch_id", e.target.value); location.hash = "#/schedule?" + q; });
    $$("[data-del]").forEach((x) => x.onclick = () => confirmBox("Remove this booking?", `"${x.dataset.t}" will be removed from the timetable.`, "Remove",
      async () => { await api("/api/events/" + x.dataset.del, { method: "DELETE" }); toast("Removed from timetable"); route(); }));
    $("#newEv") && ($("#newEv").onclick = () => eventModal());
    $("#gen") && ($("#gen").onclick = () => timetableModal(ymd(mon)));
  }

  function eventModal() {
    const staffOpts = S.meta.staff.map((s) => `<option value="${s.id}">${esc(s.name)} (${s.role})</option>`).join("");
    modal(`<h2>Schedule a class, meeting or event</h2><div id="cf"></div>
      <form id="ef"><div class="form-grid">
        <div class="field" style="grid-column:1/-1"><label>Title</label><input name="title" required></div>
        <div class="field"><label>Type</label><select name="kind"><option value="class">Class</option><option value="meeting">Meeting</option><option value="exam">Exam</option><option value="event">Event</option></select></div>
        <div class="field"><label>Batch (optional)</label><select name="batch_id"><option value="">— none / staff —</option>${batchOptions()}</select></div>
        <div class="field"><label>Host / faculty</label><select name="host_id"><option value="${S.user.id}">Me</option>${staffOpts}</select></div>
        <div class="field"><label>Department (for dept-wide)</label><select name="department_id"><option value="">—</option>${S.meta.departments.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("")}</select></div>
        <div class="field"><label>Start</label><input name="start_at" type="datetime-local" required></div>
        <div class="field"><label>End</label><input name="end_at" type="datetime-local" required></div>
        <div class="field" style="grid-column:1/-1"><label>Location / meeting link</label><input name="location" placeholder="Room 3 or https://meet…"></div>
      </div><div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary" id="sv">${icon("check")}Save</button></div></form>`, (bg, close) => {
      const f = $("#ef", bg); let force = false;
      $("#cx", bg).onclick = close;
      f.onsubmit = (e) => { e.preventDefault(); busy(e.submitter, () => save()); };
      const save = async () => {
        const v = formData(f);
        if (v.end_at <= v.start_at) return toast("End time must be after the start time.", "error");
        try {
          const r = await api("/api/events", { method: "POST", body: { ...v, force } });
          if (!r.created) {
            $("#cf", bg).innerHTML = `<div class="warnbox"><b>Clash detected</b>${r.conflicts.map((c) => `<div>${esc(c.reason)}: ${esc(c.title)} ${time(c.start_at)}–${time(c.end_at)}</div>`).join("")}<div class="small">Change the time, or press "Book anyway".</div></div>`;
            $("#sv", bg).innerHTML = icon("alert") + "Book anyway"; force = true; return;
          }
          close(); toast("Scheduled"); route();
        } catch (err) { toast(err.message, "error"); }
      };
    });
  }

  function timetableModal(week) {
    modal(`<h2>Auto-generate weekly timetable</h2>
      <p class="small muted">Builds a clash-free week for one batch. It checks every faculty member's bookings in all batches, so nobody is double-booked between online and offline batches.</p>
      <form id="gf"><div class="form-grid">
        <div class="field"><label>Batch</label><select name="batch_id">${batchOptions()}</select></div>
        <div class="field"><label>Week starting</label><input name="week_start" type="date" value="${week}"></div>
      </div>
      <div class="field"><label>Days <span class="muted">(from the batch's class days)</span></label><div class="row">${["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d, i) => `<label class="check"><input type="checkbox" name="d${i}" ${i < 5 ? "checked" : ""}>${d}</label>`).join("")}</div></div>
      <div class="field"><label>Time slots (comma separated)</label><input name="slots" id="slots"></div>
      <div class="field"><label>Subjects & sessions per week</label><div id="reqs"></div></div>
      <div id="plan"></div>
      <div class="modal-actions"><button type="button" id="cx">Close</button><button type="button" class="dark" id="pv">Preview</button><button class="primary" type="button" id="cm" disabled>${icon("check")}Add to timetable</button></div></form>`, (bg, close) => {
      const f = $("#gf", bg);
      const fill = () => {
        const b = S.meta.batches.find((x) => String(x.id) === f.batch_id.value);
        $("#slots", bg).value = b && b.mode === "online" ? "18:00-19:30, 19:45-21:00" : "09:30-11:00, 11:15-12:45, 14:00-15:30";
        if (b && b.class_days) { const d = String(b.class_days).split(",").map(Number); [0, 1, 2, 3, 4, 5, 6].forEach((i) => { f["d" + i].checked = d.includes(i); }); }
        const fb = S.meta.faculty_batches.filter((x) => String(x.batch_id) === f.batch_id.value);
        $("#reqs", bg).innerHTML = fb.length ? fb.map((x, i) => `<div class="row" style="margin-bottom:6px"><span style="flex:1">${esc(x.subject)} <span class="muted">· ${esc(x.faculty_name)}</span></span><input type="number" min="0" max="10" value="2" style="width:70px" data-i="${i}"></div>`).join("") : '<div class="muted">No faculty assigned to this batch.</div>';
        $("#reqs", bg)._fb = fb; $("#cm", bg).disabled = true; $("#plan", bg).innerHTML = "";
      };
      fill(); f.batch_id.onchange = fill;
      const body = (commit) => ({
        batch_id: +f.batch_id.value, week_start: f.week_start.value, commit,
        days: [0, 1, 2, 3, 4, 5, 6].filter((i) => f["d" + i].checked),
        slots: f.slots.value.split(",").map((s) => s.trim()).filter(Boolean),
        requirements: $$("#reqs input", bg).map((inp) => { const x = $("#reqs", bg)._fb[+inp.dataset.i]; return { subject: x.subject, faculty_id: x.faculty_id, sessions: +inp.value }; }).filter((r) => r.sessions > 0),
      });
      $("#cx", bg).onclick = close;
      $("#pv", bg).onclick = (ev) => busy(ev.currentTarget, async () => {
        try {
          const r = await api("/api/timetable/generate", { method: "POST", body: body(false) });
          $("#plan", bg).innerHTML = `<div class="card mb" style="padding:10px"><b>${r.plan.length} sessions placed</b>${r.unplaced.length ? `<div class="warnbox" style="margin-top:8px">Could not place: ${r.unplaced.map((u) => esc(u.subject + " (" + u.faculty_name + ")")).join(", ")}. Add slots or days.</div>` : ""}
            <table><tbody>${r.plan.map((p) => `<tr><td>${p.day} ${fmtDate(p.date)}</td><td>${p.slot}</td><td>${esc(p.subject)}</td><td>${esc(p.faculty_name)}</td></tr>`).join("")}</tbody></table></div>`;
          $("#cm", bg).disabled = !r.plan.length;
        } catch (e) { toast(e.message, "error"); }
      });
      $("#cm", bg).onclick = (ev) => busy(ev.currentTarget, async () => {
        try { const r = await api("/api/timetable/generate", { method: "POST", body: body(true) }); close(); toast(`${r.created} classes added`); route(); } catch (e) { toast(e.message, "error"); }
      });
    });
  }

  // ------------------------------------------------------------ announcements
  async function announcements(main) {
    const list = await api("/api/announcements");
    const admin = S.user.role === "admin";
    const canPost = admin || ["mentor", "faculty"].includes(S.user.role);
    const who = admin ? "You can announce to the whole of Skillage, a department, a role or a batch."
      : canPost ? `You can announce to the ${S.user.role === "mentor" ? "batches you mentor or teach" : "batches you teach"}.`
      : "Announcements are posted by the admin (whole Skillage) and by mentors and faculty (their batches).";
    main.innerHTML = `<div class="head"><div><h1>Announcements</h1><div class="muted">${list.length} active ${list.length === 1 ? "announcement" : "announcements"}${S.user.role === "student" ? "" : " · " + who}</div></div>${canPost ? `<button class="primary" id="na">${icon("plus")}New announcement</button>` : ""}</div>
      <div class="card">${list.length ? list.map((a) => `<div class="ann ${a.priority === "high" ? "high" : ""}"><div class="ann-ico">${icon("megaphone")}</div><div style="flex:1;min-width:0"><div class="row"><span class="t">${esc(a.title)}</span>${a.priority === "high" ? badge("high", "important") : ""}
        <span class="badge">${esc(a.scope === "all" ? "Everyone" : a.scope === "batch" ? (S.meta.batches.find((b) => String(b.id) === a.scope_value) || {}).name || "Batch" : a.scope === "department" ? (S.meta.departments.find((d) => String(d.id) === a.scope_value) || {}).name || "Department" : label(a.scope_value) + "s")}</span>
        <span class="spacer"></span>${a.created_by === S.user.id || admin ? `<button class="danger icon" data-d="${a.id}" title="Delete" aria-label="Delete">${icon("trash")}</button>` : ""}</div>
        <div style="margin-top:4px;white-space:pre-wrap">${esc(a.body)}</div><div class="small muted" style="margin-top:4px">${esc(a.author || "")} · ${fmtDT(a.created_at)}</div></div></div>`).join("") : emptyState("No announcements right now.", "megaphone")}</div>`;
    $$("[data-d]").forEach((b) => b.onclick = () => confirmBox("Delete this announcement?", "It will disappear for everyone who can see it.", "Delete",
      async () => { await api("/api/announcements/" + b.dataset.d, { method: "DELETE" }); toast("Announcement deleted"); route(); }));
    $("#na") && ($("#na").onclick = () => modal(`<h2>New announcement</h2><form id="af">
      <div class="field"><label>Title</label><input name="title" required></div>
      <div class="field"><label>Message</label><textarea name="body" required></textarea></div>
      <div class="form-grid">
        <div class="field"><label>Send to</label><select name="scope">${admin ? '<option value="all">Whole Skillage (everyone)</option><option value="department">A department</option><option value="role">A role</option><option value="batch">A batch</option>' : '<option value="batch">A batch</option>'}</select></div>
        <div class="field" id="whichf"><label>${admin ? "Which" : "Batch"}</label><select name="scope_value" required></select></div>
        <div class="field"><label>Priority</label><select name="priority"><option value="normal">Normal</option><option value="high">Important</option></select></div>
        <div class="field"><label>Expires (optional)</label><input name="expires_at" type="date"></div>
      </div><div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("megaphone")}Publish</button></div></form>`, (bg, close) => {
      const f = $("#af", bg);
      const sync = () => {
        const s = f.scope.value;
        f.scope_value.innerHTML = s === "batch" ? batchOptions() : s === "department" ? S.meta.departments.map((d) => `<option value="${d.id}">${esc(d.name)}</option>`).join("")
          : s === "role" ? ["student", "faculty", "mentor", "staff"].map((r) => `<option value="${r}">${label(r)}s</option>`).join("") : "<option value=''>—</option>";
        f.scope_value.disabled = s === "all";
        $("#whichf", bg).style.display = s === "all" ? "none" : "";
      };
      sync(); f.scope.onchange = sync; $("#cx", bg).onclick = close;
      f.onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => { try { await api("/api/announcements", { method: "POST", body: formData(f) }); close(); toast("Announcement published"); route(); } catch (err) { toast(err.message, "error"); } }); };
    }));
  }

  // ------------------------------------------------------------ reports
  const REPORT_DEFS = {
    mentors: { title: "Mentor report", desc: "Activities conducted in each mentor's batches and how those batches are doing.",
      cols: [["Mentor", (r) => `<b>${esc(r.name)}</b><div class="small muted">${esc(r.email)}</div>`], ["Batches", (r) => r.batches.map((b) => `${esc(b.name)} ${badge(b.mode)}`).join("<br>")],
        ["Students", (r) => r.students, 1], ["Activities", (r) => `<b>${r.activities_total}</b>`, 1], ["Assign. / Class", (r) => `${r.assignments} / ${r.class_activities}`, 1], ["Last 30 d", (r) => r.last_30_days, 1],
        ["Per week", (r) => num(r.activities_per_week, 1), 1], ["Conducted personally", (r) => r.conducted_personally, 1], ["Avg score", (r) => num(r.avg_student_score), 1],
        ["Submission rate", (r) => pct(r.submission_rate), 1], ["At risk", (r) => r.at_risk, 1], ["Pending eval.", (r) => r.pending_evaluations, 1], ["Status", (r) => badge(r.status)]] },
    faculty: { title: "Faculty report", desc: "Activities each faculty member has given across batches, and how quickly they evaluate.",
      cols: [["Faculty", (r) => `<b>${esc(r.name)}</b><div class="small muted">${esc(r.subjects.join(", ") || label(r.role))}</div>`],
        ["Activities", (r) => `<b>${r.activities_total}</b>`, 1], ["Assign. / Class", (r) => `${r.assignments} / ${r.class_activities}`, 1], ["Last 30 d", (r) => r.last_30_days, 1], ["Per week", (r) => num(r.activities_per_week, 1), 1],
        ["Across batches", (r) => r.per_batch.map((b) => `${esc(b.batch)}: ${b.activities}`).join("<br>")], ["Evaluated", (r) => r.evaluations_done, 1],
        ["Pending", (r) => r.pending_evaluations ? `<b style="color:var(--warn)">${r.pending_evaluations}</b>` : 0, 1], ["Turnaround (h)", (r) => num(r.avg_turnaround_hours, 0), 1],
        ["Avg score given", (r) => pct(r.avg_score_given), 1], ["Last activity", (r) => fmtDate(r.last_activity)]] },
    students: { title: "Student report", desc: "Every student's live score, components and ranks.", filter: true,
      cols: [["Student", (r) => `<a href="#/student/${r.id}">${esc(r.name)}</a><div class="small muted">${esc(r.roll_no)}</div>`], ["Batch", (r) => `${esc(r.batch_name)} ${badge(r.mode)}`],
        ["Score", (r) => `<b>${num(r.composite)}</b>`, 1], ["Assign.", (r) => pct(r.assignment_pct), 1], ["Class act.", (r) => pct(r.class_activity_pct), 1], ["On time", (r) => pct(r.timeliness_pct), 1],
        ["Completion", (r) => pct(r.completion_pct), 1], ["Missed", (r) => r.missed, 1], ["Batch rank", (r) => r.batch_rank ?? "–", 1], ["Dept rank", (r) => r.department_rank ?? "–", 1],
        ["Skillage rank", (r) => r.overall_rank ?? "–", 1], ["Trend", (r) => trend(r.trend), 1], ["Band", (r) => badge(r.band)]] },
    batches: { title: "Batch report", desc: "Each batch's performance, activity volume and risk.",
      cols: [["Batch", (r) => `<b>${esc(r.name)}</b> ${badge(r.mode)}<div class="small muted">${esc(r.department_name)} · mentor ${esc(r.mentor_name || "–")}</div>`],
        ["Students", (r) => r.students, 1], ["Avg score", (r) => `<b>${num(r.avg_score)}</b>`, 1], ["Assign. / Class", (r) => `${pct(r.avg_assignment)} / ${pct(r.avg_class_activity)}`, 1],
        ["Activities", (r) => r.activities_total, 1], ["Per week", (r) => num(r.activities_per_week, 1), 1], ["Submission rate", (r) => pct(r.submission_rate), 1],
        ["Pending eval.", (r) => r.pending_evaluations, 1], ["Excellent", (r) => r.excellent, 1], ["At risk", (r) => r.at_risk ? `<b style="color:var(--danger)">${r.at_risk}</b>` : 0, 1],
        ["Top 3", (r) => r.top_students.map((s) => `<a href="#/student/${s.id}">${esc(s.name)}</a>`).join("<br>") || "–"]] },
    departments: { title: "Department report", desc: "Department health, online vs offline comparison, and best students.",
      cols: [["Department", (r) => `<b>${esc(r.name)}</b>`], ["Batches (on / off)", (r) => `${r.batches} (${r.online_batches} / ${r.offline_batches})`, 1], ["Students", (r) => r.students, 1],
        ["Faculty", (r) => r.faculty, 1], ["Avg score", (r) => `<b>${num(r.avg_score)}</b>`, 1], ["Online avg", (r) => num(r.online_avg), 1], ["Offline avg", (r) => num(r.offline_avg), 1],
        ["Activities", (r) => r.activities_total, 1], ["Last 30 d", (r) => r.last_30_days, 1], ["Pending eval.", (r) => r.pending_evaluations, 1], ["At risk", (r) => r.at_risk, 1],
        ["Best batch", (r) => esc(r.best_batch || "–")], ["Top students", (r) => r.top_students.slice(0, 3).map((s) => `<a href="#/student/${s.id}">${esc(s.name)}</a>`).join("<br>") || "–"]] },
  };

  async function reports(main, kind) {
    const kinds = Object.keys(REPORT_DEFS).filter((k) => (S.meta.report_kinds || Object.keys(REPORT_DEFS)).includes(k));
    kind = kinds.includes(kind) ? kind : kinds[0];
    const def = REPORT_DEFS[kind];
    const own = !["admin", "academic_head", "dept_head"].includes(S.user.role);
    const scopeNote = !own ? "" : {
      faculty: "Your own activity and evaluation record.",
      mentors: "Your own mentoring record.",
      batches: "The batches you mentor.",
      students: S.user.role === "mentor" ? "Students in the batches you mentor and the batches you teach." : "Students in the batches you teach.",
    }[kind] || "";
    const qs = new URLSearchParams(location.hash.split("?")[1] || "");
    const bid = qs.get("batch_id") || "", rq = qs.get("q") || "", rpage = Math.max(1, +qs.get("page") || 1);
    const rp = new URLSearchParams();
    if (bid && def.filter) rp.set("batch_id", bid);
    if (kind === "students") { rp.set("page", rpage); rp.set("per", 50); if (rq) rp.set("q", rq); }
    const r = await api(`/api/reports/${kind}${rp.toString() ? "?" + rp : ""}`);
    main.innerHTML = `
      <div class="head"><div><h1>Reports</h1><div class="muted"><span class="live-dot"></span>Always current, nothing to generate · as of ${fmtDT(r.generated_at)}</div></div>
        <div class="row noprint"><a class="btn" href="/api/reports/${kind}.csv${bid && def.filter ? "?batch_id=" + bid : ""}">${icon("download")}Excel / CSV</a><button data-print>${icon("printer")}Print / PDF</button></div></div>
      <div class="tabs noprint">${kinds.map((k) => `<a href="#/reports/${k}" class="${k === kind ? "active" : ""}">${own && (k === "faculty" || k === "mentors") ? "My " + REPORT_DEFS[k].title.replace(" report", "").toLowerCase() + " report" : REPORT_DEFS[k].title.replace(" report", "")}</a>`).join("")}</div>
      <div class="card"><div class="row mb"><div><h2 style="margin:0 0 2px">${def.title}</h2><div class="small muted">${scopeNote ? `<b>${scopeNote}</b> ` : ""}${def.desc}</div></div><span class="spacer"></span>
        ${kind === "students" ? `<input id="rq" type="search" class="noprint" placeholder="Search name or roll number" style="width:auto;min-width:220px" value="${esc(rq)}">` : ""}
        ${def.filter ? `<select id="rb" style="width:auto;min-width:200px" class="noprint">${batchOptions(bid, true)}</select>` : ""}</div>
        <div class="tablewrap"><table><thead><tr>${def.cols.map((c) => `<th class="${c[2] ? "num" : ""}">${c[0]}</th>`).join("")}</tr></thead>
        <tbody>${r.rows.map((row) => `<tr>${def.cols.map((c) => `<td class="${c[2] ? "num" : ""}">${c[1](row)}</td>`).join("")}</tr>`).join("") || `<tr><td colspan="${def.cols.length}">${emptyState(rq ? "No students match." : "No data in your scope yet.", "chart")}</td></tr>`}</tbody></table></div>
        ${r.total !== undefined ? `<div class="noprint">${pagerHtml(r.total, r.page, r.per, "students")}</div>` : ""}</div>`;
    const go = (o) => { const n = new URLSearchParams({ ...(bid ? { batch_id: bid } : {}), ...(rq ? { q: rq } : {}), ...o }); [...n.keys()].forEach((k) => !n.get(k) && n.delete(k)); location.hash = `#/reports/${kind}` + (n.toString() ? "?" + n : ""); };
    $("#rb") && ($("#rb").onchange = (e) => go({ batch_id: e.target.value, page: "" }));
    $("#rq") && ($("#rq").oninput = debounce((e) => go({ q: e.target.value.trim(), page: "" }), 500));
    $$("[data-page]", main).forEach((b) => b.onclick = () => go({ page: b.dataset.page }));
    if (rq && $("#rq")) { const i = $("#rq"); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
  }

  // ------------------------------------------------------------ voice assistant
  const chatLog = [];
  let speakOn = true;
  try { speakOn = localStorage.getItem("sk_speak") !== "0"; } catch (e) {}

  function speak(text) {
    if (!speakOn || !("speechSynthesis" in window)) return;
    speechSynthesis.cancel();
    const u = new SpeechSynthesisUtterance(text);
    const v = speechSynthesis.getVoices();
    u.voice = v.find((x) => x.lang === "en-IN") || v.find((x) => x.lang.startsWith("en")) || null;
    u.rate = 1.02;
    speechSynthesis.speak(u);
  }

  function cardHtml(c) {
    if (c.type === "student") {
      const p = c.data;
      return `<div class="mini"><div class="row"><b><a href="#/student/${p.id}">${esc(p.name)}</a></b><span class="muted">${esc(p.roll_no)} · ${esc(p.batch_name)}</span>${badge(p.band)}</div>
        <div class="stats"><div><b>${num(p.composite)}</b>score</div><div><b>${p.batch_rank ?? "–"}</b>batch rank</div><div><b>${pct(p.assignment_pct)}</b>assign.</div><div><b>${pct(p.class_activity_pct)}</b>class act.</div></div></div>`;
    }
    if (c.type === "leaderboard") {
      return `<div class="mini"><b>${esc(c.data.scope)}${c.data.mode ? " · " + esc(c.data.mode) : ""}</b>${c.data.students.map((s) => `<div class="row" style="margin-top:4px"><span class="pos p${s.position}">${s.position}</span><a href="#/student/${s.id}">${esc(s.name)}</a><span class="muted small">${esc(s.batch_name)}</span><span class="spacer"></span><b>${num(s.score)}</b></div>`).join("")}</div>`;
    }
    if (c.type === "choices") {
      return `<div class="chips" style="margin-top:8px">${c.data.map((m) => `<button class="chip" data-q="Tell me about ${esc(m.name)} ${esc(m.roll_no)}">${esc(m.name)} · ${esc(m.batch)}</button>`).join("")}</div>`;
    }
    return "";
  }

  function renderChat() {
    const el = $("#chat");
    if (!el) return;
    el.innerHTML = chatLog.length ? chatLog.map((m) => m.me ? `<div class="msg me">${esc(m.text)}</div>`
      : `<div class="msg bot ${m.thinking ? "thinking" : ""}">${esc(m.text)}${(m.cards || []).map(cardHtml).join("")}<div class="meta">${m.engine === "claude" ? "Claude AI" : m.engine === "built-in" ? "Built-in engine" : ""}${m.note ? " · " + esc(m.note) : ""}</div></div>`).join("")
      : `<div class="empty">${icon("mic")}Tap the microphone and ask, for example:<br><i>“Tell me about Diya Chopra”</i> · <i>“Who is the best offline student?”</i></div>`;
    el.scrollTop = el.scrollHeight;
    $$("[data-q]", el).forEach((b) => b.onclick = () => askQ(b.dataset.q));
  }

  async function askQ(q) {
    q = (q || "").trim(); if (!q) return;
    chatLog.push({ me: true, text: q }); chatLog.push({ text: "Thinking…", thinking: true }); renderChat();
    try {
      const r = await api("/api/assistant/ask", { method: "POST", body: { question: q } });
      chatLog.pop(); chatLog.push({ text: r.answer, cards: r.cards, engine: r.engine, note: r.note }); speak(r.answer);
    } catch (e) { chatLog.pop(); chatLog.push({ text: "Sorry: " + e.message }); }
    renderChat();
  }

  async function assistantPage(main) {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    main.innerHTML = `
      <div class="head"><div><h1>Ask about any student</h1><div class="muted">Speak or type. Answers come from live data and are read aloud. ${S.meta.ai_enabled ? "Engine: Claude AI." : "Engine: built-in (add an Anthropic API key for free-form questions)."}</div></div>
        <label class="check"><input type="checkbox" id="spk" ${speakOn ? "checked" : ""}> Read answers aloud</label></div>
      <div class="card mb"><div class="chat" id="chat"></div></div>
      <div class="card"><div class="row" style="gap:16px">
        <button class="mic" id="mic" title="Tap to speak" aria-label="Tap to speak">${icon("mic")}</button>
        <form id="qf" style="flex:1;display:flex;gap:8px;min-width:240px"><input id="q" placeholder="${SR ? "Listening fills this in… or type here" : "Voice needs Chrome or Edge - type your question"}" autocomplete="off"><button class="primary">Ask</button></form>
      </div>
      <div class="chips" style="margin-top:14px">${["Who is the best student in Skillage?", "Best offline student", "Top students in DM Online 1", "Students at risk in Accounting", "Tell me about Diya Chopra", "Pending evaluations", "How is Ravi Shankar doing?", "Tell me about mentor Suresh Babu", "What is the schedule today?", "How is the Accounting department?"].map((q) => `<button class="chip" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div></div>`;
    renderChat();
    $$(".chips > [data-q]", main).forEach((b) => b.onclick = () => askQ(b.dataset.q));
    $("#spk").onchange = (e) => { speakOn = e.target.checked; try { localStorage.setItem("sk_speak", speakOn ? "1" : "0"); } catch (x) {} if (!speakOn) speechSynthesis.cancel(); };
    $("#qf").onsubmit = (e) => { e.preventDefault(); const v = $("#q").value; $("#q").value = ""; askQ(v); };
    const mic = $("#mic");
    if (!SR) { mic.disabled = true; mic.title = "Voice input needs Chrome or Edge on localhost/https"; return; }
    let rec = null;
    mic.onclick = () => {
      if (rec) { rec.stop(); return; }
      if ("speechSynthesis" in window) speechSynthesis.cancel();
      rec = new SR(); rec.lang = "en-IN"; rec.interimResults = true; rec.maxAlternatives = 1;
      let finalText = "";
      rec.onresult = (ev) => {
        let interim = "";
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          if (ev.results[i].isFinal) finalText += ev.results[i][0].transcript; else interim += ev.results[i][0].transcript;
        }
        $("#q").value = finalText + interim;
      };
      rec.onerror = (ev) => toast("Microphone: " + ev.error, "error");
      rec.onend = () => { mic.classList.remove("live"); rec = null; const v = $("#q").value.trim(); if (v) { $("#q").value = ""; askQ(v); } };
      mic.classList.add("live"); rec.start();
    };
  }

  // ------------------------------------------------------------ refer & earn
  const inr = (v) => "₹" + Number(v || 0).toLocaleString("en-IN", { maximumFractionDigits: 0 });
  const REF_STATUS = { new: ["New", "b-pending"], contacted: ["Contacted", "b-good"], enrolled: ["Enrolled", "b-evaluated"], not_interested: ["Not interested", ""] };
  const refBadge = (s) => `<span class="badge ${REF_STATUS[s][1]}">${REF_STATUS[s][0]}</span>`;
  const shareText = (r) => `Hi! I'm with Skillage. Use my referral code ${r.code} when you join a Skillage course (AI integrated, job-ready training). Ask me for details!`;
  const waLink = (r) => "https://wa.me/?text=" + encodeURIComponent(shareText(r));

  function referModal(r, after) {
    modal(`<h2>Refer a friend</h2><p class="muted">When your friend enrols in a Skillage course, you earn <b>${inr(r.reward)}</b>.</p><form id="rff">
      <div class="form-grid">
        <div class="field" style="grid-column:1/-1"><label>Friend's name</label><input name="name" required placeholder="e.g. Arjun Kumar"></div>
        <div class="field"><label>Mobile number</label><input name="phone" required inputmode="tel" placeholder="10-digit number"></div>
        <div class="field"><label>Email (optional)</label><input name="email" type="email"></div>
        <div class="field" style="grid-column:1/-1"><label>Interested in</label><select name="course"><option value="">Not sure yet</option>${r.courses.map((c) => `<option>${esc(c)}</option>`).join("")}</select></div>
        <div class="field" style="grid-column:1/-1"><label>Note for our team (optional)</label><textarea name="note" rows="2" style="min-height:60px" placeholder="Best time to call, background, etc."></textarea></div>
      </div>
      <div class="infobox mb">Our admissions team will call your friend. Please make sure they're happy to be contacted.</div>
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("gift")}Send referral</button></div></form>`, (bg, close) => {
      $("#cx", bg).onclick = close;
      const f = $("#rff", bg);
      f.onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => {
        try { await api("/api/referrals", { method: "POST", body: formData(f) }); close(); toast("Referral sent. We'll keep you posted."); after ? after() : route(); } catch (err) { toast(err.message, "error"); }
      }); };
    });
  }

  function copyCode(code) {
    navigator.clipboard.writeText(code).then(() => toast("Referral code copied"), () => toast("Copy not allowed here. Select the code instead.", "error"));
  }

  function referCardHtml(r) {
    const s = r.stats;
    return `<div class="card refer">
      <div class="refer-top"><div><div class="eyebrow" style="color:#bff0e3">Refer &amp; Earn</div><h2>Earn ${inr(r.reward)} for every friend who joins</h2>
        <p>Refer a friend to any Skillage course. When they enrol, the reward is yours.</p></div><div class="refer-gift">${icon("gift")}</div></div>
      <div class="refer-code"><span>Your code</span><b>${esc(r.code)}</b><button class="sm ghost" data-copy="${esc(r.code)}" aria-label="Copy code">Copy</button></div>
      <div class="refer-stats"><div><b>${s.referred}</b>referred</div><div><b>${s.enrolled}</b>joined</div><div><b>${inr(s.earned)}</b>earned</div></div>
      <div class="refer-actions"><button class="dark" data-refer>${icon("plus")}Refer a friend</button><a class="btn" href="${waLink(r)}" target="_blank" rel="noopener">${icon("megaphone")}Share on WhatsApp</a></div>
      <a class="refer-link" href="#/refer">My referrals →</a>
    </div>`;
  }

  // loads the card into a placeholder so the dashboard itself isn't held up
  async function mountRefer(slot) {
    if (!slot) return;
    try {
      const r = await api("/api/referrals/mine");
      if (!slot.isConnected) return;
      slot.innerHTML = referCardHtml(r);
      $("[data-refer]", slot).onclick = () => referModal(r);
      $("[data-copy]", slot).onclick = (e) => copyCode(e.currentTarget.dataset.copy);
    } catch (e) { slot.innerHTML = ""; }
  }

  async function referPage(main) {
    const r = await api("/api/referrals/mine");
    const s = r.stats;
    main.innerHTML = `
      <div class="head"><div><div class="eyebrow">Refer &amp; Earn</div><h1>My referrals</h1><div class="muted">Earn ${inr(r.reward)} for every friend who enrols in a Skillage course.</div></div>
        <div class="row"><a class="btn" href="${waLink(r)}" target="_blank" rel="noopener">${icon("megaphone")}Share on WhatsApp</a><button class="primary" id="rf">${icon("plus")}Refer a friend</button></div></div>
      <div class="grid g-21 mb">
        <div class="card"><div class="card-h"><h2>${icon("spark")}How it works</h2></div>
          <div class="steps">
            <div><span>1</span><b>Share your code</b><small>Send <b>${esc(r.code)}</b> to friends, or add them here so we can call them.</small></div>
            <div><span>2</span><b>We guide them</b><small>Our admissions team helps them pick the right course.</small></div>
            <div><span>3</span><b>You earn ${inr(r.reward)}</b><small>Credited as soon as your friend enrols.</small></div>
          </div>
          <div class="refer-code" style="margin-top:14px"><span>Your code</span><b>${esc(r.code)}</b><button class="sm" data-copy="${esc(r.code)}">Copy</button></div>
        </div>
        <div class="kpis" style="grid-template-columns:1fr 1fr;margin:0">
          ${kpi("users", "Friends referred", s.referred)}${kpi("check", "Enrolled", s.enrolled)}${kpi("gift", "Total earned", inr(s.earned))}${kpi("clock", "Payout pending", inr(s.pending), s.pending > 0)}
        </div>
      </div>
      <div class="card"><div class="card-h"><h2>${icon("inbox")}Friends you referred</h2></div>
        <div class="tablewrap"><table><thead><tr><th>Friend</th><th>Interested in</th><th>Referred on</th><th>Status</th><th class="num">Reward</th></tr></thead><tbody>
        ${r.items.map((x) => `<tr><td><b>${esc(x.name)}</b><div class="small muted">${esc(x.phone)}${x.email ? " · " + esc(x.email) : ""}</div></td><td>${esc(x.course || "Not sure yet")}</td>
          <td>${fmtDate(x.created_at)}</td><td>${refBadge(x.status)}</td>
          <td class="num">${x.status === "enrolled" ? `<b>${inr(x.reward)}</b><div class="small ${x.paid_at ? "muted" : "warn-text"}">${x.paid_at ? "Paid " + fmtDate(x.paid_at) : "Payout pending"}</div>` : "–"}</td></tr>`).join("")
          || `<tr><td colspan="5">${emptyState("You haven't referred anyone yet. Your first reward is one friend away.", "gift")}</td></tr>`}
        </tbody></table></div></div>`;
    $("#rf").onclick = () => referModal(r);
    $$("[data-copy]", main).forEach((b) => b.onclick = () => copyCode(b.dataset.copy));
  }

  async function manageReferrals(main, head) {
    const list = await api("/api/admin/referrals");
    const count = (st) => list.filter((x) => x.status === st).length;
    const unpaid = list.filter((x) => x.status === "enrolled" && !x.paid_at).reduce((a, x) => a + (x.reward || 0), 0);
    main.innerHTML = head("") + `
      <div class="kpis">${kpi("inbox", "New leads", count("new"), count("new") > 0)}${kpi("users", "Contacted", count("contacted"))}${kpi("check", "Enrolled", count("enrolled"))}${kpi("gift", "Rewards to pay", inr(unpaid), unpaid > 0)}</div>
      <div class="card mb"><div class="filters"><input id="q" type="search" placeholder="Search friend or referrer" style="max-width:280px">
        <div class="seg" id="fs"><button data-s="" class="on">All</button>${Object.entries(REF_STATUS).map(([k, v]) => `<button data-s="${k}">${v[0]}</button>`).join("")}<button data-s="unpaid">To pay</button></div>
        <span class="spacer"></span><span class="small muted" id="cnt"></span></div></div>
      <div class="card"><div class="tablewrap"><table><thead><tr><th>Friend</th><th>Interested in</th><th>Referred by</th><th>Date</th><th>Status</th><th class="num">Reward</th></tr></thead><tbody id="tb"></tbody></table></div></div>`;
    let st = "";
    const draw = () => {
      const q = $("#q").value.trim().toLowerCase();
      const f = list.filter((x) => (st === "" || (st === "unpaid" ? x.status === "enrolled" && !x.paid_at : x.status === st)) &&
        (!q || (x.name + " " + x.phone + " " + (x.email || "") + " " + x.referrer_name + " " + x.referrer_code).toLowerCase().includes(q)));
      $("#cnt").textContent = `${f.length} of ${list.length}`;
      $("#tb").innerHTML = f.map((x) => `<tr><td><b>${esc(x.name)}</b><div class="small muted">${esc(x.phone)}${x.email ? " · " + esc(x.email) : ""}</div>${x.note ? `<div class="small muted">“${esc(x.note)}”</div>` : ""}</td>
        <td>${esc(x.course || "Not sure")}</td><td>${esc(x.referrer_name)} ${roleBadge(x.referrer_role)}<div class="small muted">${esc(x.referrer_code)}</div></td><td>${fmtDate(x.created_at)}</td>
        <td><select data-st="${x.id}" style="width:auto" ${x.paid_at ? "disabled" : ""}>${Object.entries(REF_STATUS).map(([k, v]) => `<option value="${k}" ${k === x.status ? "selected" : ""}>${v[0]}</option>`).join("")}</select></td>
        <td class="num">${x.status === "enrolled" ? `<b>${inr(x.reward)}</b><div>${x.paid_at ? `<span class="small muted">Paid ${fmtDate(x.paid_at)}</span>` : `<button class="sm primary" data-pay="${x.id}">Mark paid</button>`}</div>` : "–"}</td></tr>`).join("")
        || `<tr><td colspan="6">${emptyState(list.length ? "Nothing matches." : "No referrals yet.", "gift")}</td></tr>`;
      $$("[data-st]").forEach((s) => s.onchange = async () => {
        try { await api("/api/referrals/" + s.dataset.st, { method: "PUT", body: { status: s.value } }); toast(s.value === "enrolled" ? "Marked enrolled. Reward credited to the referrer." : "Status updated"); route(); } catch (e) { toast(e.message, "error"); route(); }
      });
      $$("[data-pay]").forEach((b) => b.onclick = () => {
        const x = list.find((y) => String(y.id) === b.dataset.pay);
        confirmBox(`Mark ${inr(x.reward)} as paid to ${x.referrer_name}?`, "Use this once the reward has actually been paid. It can't be undone.", "Mark paid",
          async () => { await api("/api/referrals/" + x.id, { method: "PUT", body: { paid: true } }); toast("Reward marked as paid"); route(); });
      });
    };
    $("#q").oninput = draw;
    $$("#fs button").forEach((b) => b.onclick = () => { st = b.dataset.s; $$("#fs button").forEach((x) => x.classList.toggle("on", x === b)); draw(); });
    draw();
  }

  // ------------------------------------------------------------ administration (admin + academic head)
  const ROLE_LABEL = { student: "Student", faculty: "Faculty", mentor: "Mentor", dept_head: "Department head", academic_head: "Academic head", admin: "Admin" };
  const roleBadge = (r) => `<span class="badge b-r-${esc(r)}">${esc(ROLE_LABEL[r] || label(r))}</span>`;
  const statusBadge = (a) => (a ? `<span class="badge b-evaluated">Active</span>` : `<span class="badge">Inactive</span>`);
  const deptOptions = (sel, blank) => (blank !== undefined ? `<option value="">${esc(blank)}</option>` : "") +
    S.meta.departments.map((d) => `<option value="${d.id}" ${String(sel) === String(d.id) ? "selected" : ""}>${esc(d.name)}</option>`).join("");
  const mentorOptions = (sel) => `<option value="">No mentor yet</option>` + S.meta.staff.filter((s) => s.role === "mentor")
    .map((s) => `<option value="${s.id}" ${String(sel) === String(s.id) ? "selected" : ""}>${esc(s.name)}</option>`).join("");
  const teacherOptions = (sel) => S.meta.staff.map((s) => `<option value="${s.id}" ${String(sel) === String(s.id) ? "selected" : ""}>${esc(s.name)} (${esc(ROLE_LABEL[s.role])})</option>`).join("");

  // reload shared lists (batches, staff, departments) so every page shows the change, then re-render
  async function changed(msg) {
    S.meta = await api("/api/meta");
    if (msg) toast(msg);
    route();
  }

  function credentialsModal(title, email, password, note) {
    modal(`<h2>${esc(title)}</h2><p class="muted">${esc(note || "Share these login details. The password is shown only once.")}</p>
      <div class="cred"><div><span>Email</span><b>${esc(email)}</b></div><div><span>Password</span><b id="cpw">${esc(password)}</b></div></div>
      <div class="modal-actions"><button id="cp">${icon("tasks")}Copy details</button><button class="primary" id="ok">Done</button></div>`, (bg, close) => {
      $("#ok", bg).onclick = close;
      $("#cp", bg).onclick = async () => {
        try { await navigator.clipboard.writeText(`Skillage login\nEmail: ${email}\nPassword: ${password}\nhttp://${location.host}`); toast("Copied"); } catch (e) { toast("Copy not allowed here. Select the text instead.", "error"); }
      };
    }, "sm");
  }

  // shared submit wrapper for admin forms
  function adminForm(bg, sel, fn) {
    const f = $(sel, bg);
    f.onsubmit = (e) => { e.preventDefault(); busy(e.submitter, async () => { try { await fn(formData(f), f); } catch (err) { toast(err.message, "error"); } }); };
    return f;
  }

  function studentModal(st, presetBatch) {
    const edit = !!st;
    modal(`<h2>${edit ? "Edit student" : "Add student"}</h2><form id="smf">
      <div class="form-grid">
        <div class="field" style="grid-column:1/-1"><label>Full name</label><input name="name" required value="${esc(st?.name || "")}" placeholder="e.g. Ananya Gupta"></div>
        <div class="field"><label>Email (login)</label><input name="email" type="email" required value="${esc(st?.email || "")}" placeholder="name@student.skillage.in"></div>
        <div class="field"><label>Phone</label><input name="phone" value="${esc(st?.phone || "")}" placeholder="optional"></div>
        <div class="field"><label>Batch</label><select name="batch_id" required>${batchOptions(st?.batch_id || presetBatch || "")}</select></div>
        <div class="field"><label>Roll number</label><input name="roll_no" value="${esc(st?.roll_no || "")}" placeholder="${edit ? "" : "Leave blank to auto-number"}"></div>
        ${edit ? "" : `<div class="field" style="grid-column:1/-1"><label>Password</label><input name="password" placeholder="Leave blank to generate one"></div>`}
      </div>
      ${edit ? `<div class="infobox mb">Moving a student to another batch keeps all their past scores.</div>` : ""}
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}${edit ? "Save changes" : "Add student"}</button></div></form>`, (bg, close) => {
      $("#cx", bg).onclick = close;
      adminForm(bg, "#smf", async (v) => {
        if (edit) { await api("/api/users/" + st.id, { method: "PUT", body: v }); close(); return changed("Student updated"); }
        const r = await api("/api/users", { method: "POST", body: { ...v, role: "student" } });
        close(); await changed(`${v.name} added (roll ${r.roll_no})`);
        if (r.generated) credentialsModal("Student added", r.email, r.password);
      });
    });
  }

  function staffModal(u, presetRole = "faculty") {
    const edit = !!u;
    const roles = ["faculty", "mentor", "dept_head", "academic_head"].concat(S.user.role === "admin" ? ["admin"] : []);
    const role0 = u?.role || presetRole;
    modal(`<h2>${edit ? "Edit " + esc(u.name) : "Add " + esc((ROLE_LABEL[presetRole] || "staff").toLowerCase())}</h2><form id="stf">
      <div class="form-grid">
        <div class="field" style="grid-column:1/-1"><label>Full name</label><input name="name" required value="${esc(u?.name || "")}"></div>
        <div class="field"><label>Email (login)</label><input name="email" type="email" required value="${esc(u?.email || "")}" placeholder="name@skillage.in"></div>
        <div class="field"><label>Phone</label><input name="phone" value="${esc(u?.phone || "")}" placeholder="optional"></div>
        <div class="field"><label>Role</label><select name="role">${roles.map((r) => `<option value="${r}" ${r === role0 ? "selected" : ""}>${ROLE_LABEL[r]}</option>`).join("")}</select></div>
        <div class="field"><label>Department <span class="muted" id="dreq"></span></label><select name="department_id">${deptOptions(u?.department_id || "", "None")}</select></div>
        ${edit ? "" : `<div class="field" style="grid-column:1/-1"><label>Password</label><input name="password" placeholder="Leave blank to generate one"></div>
        <div id="firstClass" style="grid-column:1/-1"><h3 style="margin-top:4px">First class (optional)</h3><div class="form-grid">
          <div class="field"><label>Batch</label><select name="batch_id"><option value="">Assign later</option>${batchOptions()}</select></div>
          <div class="field"><label>Subject</label><select name="subject"><option value="">Choose a batch first</option></select></div></div></div>`}
      </div>
      <div class="infobox mb" id="roleHelp"></div>
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}${edit ? "Save changes" : "Add"}</button></div></form>`, (bg, close) => {
      const f = $("#stf", bg);
      const help = {
        faculty: "Faculty see the batches they are assigned to teach, their own tasks and their own report.",
        mentor: "Mentors look after whole batches. Assign batches to them under Batches.",
        dept_head: "Department heads see everything in their department.",
        academic_head: "Academic heads see everything and can manage people and batches.",
        admin: "Admins can manage everything, including other admins.",
      };
      const sync = () => {
        $("#roleHelp", bg).textContent = help[f.role.value];
        $("#dreq", bg).textContent = f.role.value === "dept_head" ? "(required)" : "";
        $("#firstClass", bg) && ($("#firstClass", bg).style.display = ["faculty", "mentor"].includes(f.role.value) ? "" : "none");
      };
      sync(); f.role.onchange = sync;
      if (f.batch_id) f.batch_id.onchange = () => {
        const list = subjectsOf(f.batch_id.value);
        f.subject.innerHTML = f.batch_id.value ? list.map((x) => `<option value="${esc(x)}">${esc(x)}${teacherOf(f.batch_id.value, x).length ? " · " + esc(teacherOf(f.batch_id.value, x).join(", ")) : " · no teacher yet"}</option>`).join("") || `<option value="">No subjects in this batch</option>` : `<option value="">Choose a batch first</option>`;
      };
      $("#cx", bg).onclick = close;
      adminForm(bg, "#stf", async (v) => {
        if (edit) { await api("/api/users/" + u.id, { method: "PUT", body: v }); close(); return changed("Saved"); }
        const r = await api("/api/users", { method: "POST", body: v });
        close(); await changed(`${v.name} added as ${ROLE_LABEL[v.role].toLowerCase()}`);
        if (r.generated) credentialsModal(`${ROLE_LABEL[v.role]} added`, r.email, r.password);
      });
    });
  }

  const DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const daysOf = (v) => (Array.isArray(v) ? v : String(v || "").split(",").filter((x) => x !== "").map(Number));
  const daysText = (v) => { const d = daysOf(v); return d.length ? d.map((x) => DAYS[x]).join(", ") : "No class days"; };
  const subjectsOf = (bid) => S.meta.batch_subjects.filter((x) => String(x.batch_id) === String(bid)).map((x) => x.subject);
  const teacherOf = (bid, subject) => S.meta.faculty_batches.filter((x) => String(x.batch_id) === String(bid) && x.subject === subject).map((x) => x.faculty_name);

  function batchModal(b) {
    const edit = !!b;
    const days0 = edit ? daysOf(b.class_days) : [0, 1, 2, 3, 4];
    let subjects = edit ? (b.subjects ? b.subjects.map((x) => x.subject) : subjectsOf(b.id)) : [];
    const count = edit ? (b.students ?? (S.meta.batches.find((x) => x.id === b.id) || {}).students ?? 0) : 0;
    modal(`<h2>${edit ? "Edit " + esc(b.name) : "Create batch"}</h2><form id="bmf" novalidate>
      <div class="form-grid">
        <div class="field" style="grid-column:1/-1"><label>Batch name</label><input name="name" required value="${esc(b?.name || "")}" placeholder="e.g. DM Online 2"></div>
        <div class="field"><label>Department</label><select name="department_id" required>${deptOptions(b?.department_id || "")}</select></div>
        <div class="field"><label>Mode</label><div class="seg" id="modeSeg"><button type="button" data-m="offline">${icon("users")}Offline</button><button type="button" data-m="online">${icon("spark")}Online</button></div>
          <input type="hidden" name="mode" value="${esc(b?.mode || "offline")}"><div class="small muted" id="modeNote" style="margin-top:4px"></div></div>
        <div class="field" style="grid-column:1/-1"><label>Active class days</label>
          <div class="daypick" id="days">${DAYS.map((d, i) => `<label><input type="checkbox" value="${i}" ${days0.includes(i) ? "checked" : ""}><span>${d}</span></label>`).join("")}</div>
          <div class="small muted" style="margin-top:4px"><a href="#" data-preset="0,1,2,3,4">Mon–Fri</a> · <a href="#" data-preset="0,1,2,3,4,5">Mon–Sat</a> · <a href="#" data-preset="5,6">Weekends</a></div></div>
        <div class="field" style="grid-column:1/-1"><label>Subjects taught in this batch</label>
          <div class="chipin" id="subjBox"><span id="subjChips"></span><input id="subjIn" list="subjSug" placeholder="Type a subject and press Enter"></div><datalist id="subjSug"></datalist>
          <div class="small muted" style="margin-top:4px" id="subjHint">Teachers are assigned to these subjects next.</div></div>
        <div class="field" style="grid-column:1/-1"><label>Mentor</label><select name="mentor_id">${mentorOptions(b?.mentor_id || "")}</select></div>
        <div class="field"><label>Start date</label><input name="start_date" type="date" value="${esc(b?.start_date || "")}"></div>
        <div class="field"><label>End date</label><input name="end_date" type="date" value="${esc(b?.end_date || "")}"></div>
      </div>
      <div class="infobox mb">${icon("users")} <b>Students: ${count}.</b> This number isn't entered here. It is counted from the student profiles enrolled in this batch (Add student / Import students).</div>
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}${edit ? "Save changes" : "Create batch"}</button></div></form>`, (bg, close) => {
      const f = $("#bmf", bg);
      const setMode = (m) => { f.mode.value = m; $$("#modeSeg button", bg).forEach((x) => x.classList.toggle("on", x.dataset.m === m)); };
      setMode(f.mode.value);
      $$("#modeSeg button", bg).forEach((x) => x.onclick = () => setMode(x.dataset.m));
      $$("[data-preset]", bg).forEach((a) => a.onclick = (e) => { e.preventDefault(); const set = a.dataset.preset.split(",").map(Number); $$("#days input", bg).forEach((c) => c.checked = set.includes(+c.value)); });
      const locked = edit ? new Set(S.meta.faculty_batches.filter((x) => x.batch_id === b.id).map((x) => x.subject)) : new Set();
      const drawSubj = () => {
        $("#subjChips", bg).innerHTML = subjects.map((x, k) => `<span class="chip-tag">${esc(x)}${locked.has(x) ? `<i title="A teacher is assigned">${icon("users")}</i>` : `<button type="button" data-rm="${k}" aria-label="Remove ${esc(x)}">${icon("x")}</button>`}</span>`).join("");
        $$("[data-rm]", bg).forEach((r) => r.onclick = () => { subjects.splice(+r.dataset.rm, 1); drawSubj(); });
      };
      const sugg = () => {
        const same = S.meta.batches.filter((x) => String(x.department_id) === f.department_id.value).map((x) => x.id);
        $("#subjSug", bg).innerHTML = [...new Set(S.meta.batch_subjects.filter((x) => same.includes(x.batch_id)).map((x) => x.subject))].map((x) => `<option value="${esc(x)}">`).join("");
      };
      const addSubj = () => {
        $("#subjIn", bg).value.split(",").map((x) => x.trim()).filter(Boolean).forEach((x) => { if (!subjects.some((y) => y.toLowerCase() === x.toLowerCase())) subjects.push(x); });
        $("#subjIn", bg).value = ""; drawSubj();
      };
      $("#subjIn", bg).onkeydown = (e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); addSubj(); } };
      $("#subjIn", bg).onchange = addSubj;
      $("#subjBox", bg).onclick = () => $("#subjIn", bg).focus();
      const syncModes = () => {
        const dep = S.meta.departments.find((x) => String(x.id) === f.department_id.value);
        const ok = String(dep?.modes || "online,offline").split(",");
        $$("#modeSeg button", bg).forEach((x) => { const allowed = ok.includes(x.dataset.m); x.disabled = !allowed; x.title = allowed ? "" : `${dep ? dep.name : "This department"} doesn't run ${x.dataset.m} batches`; });
        if (!ok.includes(f.mode.value)) setMode(ok[0]);
        $("#modeNote", bg).textContent = ok.length === 1 ? `${dep.name} runs ${ok[0]} batches only.` : "";
      };
      f.department_id.onchange = () => { sugg(); syncModes(); }; sugg(); syncModes(); drawSubj();
      $("#cx", bg).onclick = close;
      f.onsubmit = (e) => {
        e.preventDefault(); addSubj();
        const v = formData(f);
        v.class_days = $$("#days input", bg).filter((c) => c.checked).map((c) => +c.value);
        v.subjects = subjects;
        if (!v.name.trim()) return toast("Enter a batch name.", "error");
        if (!v.class_days.length) return toast("Pick at least one class day.", "error");
        if (!v.subjects.length) return toast("Add at least one subject.", "error");
        busy(e.submitter, async () => {
          try {
            if (edit) { await api("/api/batches/" + b.id, { method: "PUT", body: v }); close(); return changed("Batch updated"); }
            await api("/api/batches", { method: "POST", body: v }); close(); changed(`${v.name} created. Next: assign a teacher to each subject and add students.`);
          } catch (err) { toast(err.message, "error"); }
        });
      };
    });
  }

  function mentorModal(batchId, mentorId) {
    const sorted = [...S.meta.batches].sort((a, b) => (a.mentor_id ? 1 : 0) - (b.mentor_id ? 1 : 0));
    modal(`<h2>Assign mentor</h2><form id="mmf">
      <div class="field"><label>Batch</label><select name="batch_id">${sorted.map((b) => `<option value="${b.id}" ${String(b.id) === String(batchId) ? "selected" : ""}>${esc(b.name)}${b.mentor_name ? " · now " + esc(b.mentor_name) : " · no mentor"}</option>`).join("")}</select></div>
      <div class="field"><label>Mentor</label><select name="mentor_id" required>${mentorOptions(mentorId || "")}</select></div>
      ${S.meta.staff.some((s) => s.role === "mentor") ? "" : `<div class="warnbox">There are no mentors yet. Add a mentor first.</div>`}
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}Assign</button></div></form>`, (bg, close) => {
      $("#cx", bg).onclick = close;
      adminForm(bg, "#mmf", async (v) => {
        if (!v.mentor_id) return toast("Choose a mentor.", "error");
        await api("/api/batches/" + v.batch_id, { method: "PUT", body: { mentor_id: v.mentor_id } }); close(); changed("Mentor assigned");
      });
    }, "sm");
  }

  function teacherModal(batchId, facultyId, subject) {
    modal(`<h2>Assign teacher to a subject</h2><form id="tmf">
      <div class="field"><label>Batch</label><select name="batch_id" required>${batchOptions(batchId || "")}</select></div>
      <div class="field"><label>Subject</label><select name="subject" required></select><div class="small muted" id="subjNote" style="margin-top:4px"></div></div>
      <div class="field"><label>Teacher</label><select name="faculty_id" required>${teacherOptions(facultyId || "")}</select></div>
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}Assign</button></div></form>`, (bg, close) => {
      const f = $("#tmf", bg);
      const subj = () => {
        const list = subjectsOf(f.batch_id.value);
        const open = list.filter((x) => !teacherOf(f.batch_id.value, x).length);
        const pick = subject && list.includes(subject) ? subject : open[0] || list[0];
        f.subject.innerHTML = list.map((x) => { const t = teacherOf(f.batch_id.value, x); return `<option value="${esc(x)}" ${x === pick ? "selected" : ""}>${esc(x)}${t.length ? " · " + esc(t.join(", ")) : " · no teacher yet"}</option>`; }).join("")
          || `<option value="">This batch has no subjects yet</option>`;
        $("#subjNote", bg).innerHTML = list.length ? "Subjects come from the batch. Edit the batch to add more." : `<span class="warn-text">Edit the batch and add its subjects first.</span>`;
      };
      subj(); f.batch_id.onchange = () => { subject = null; subj(); };
      $("#cx", bg).onclick = close;
      adminForm(bg, "#tmf", async (v) => { await api(`/api/batches/${v.batch_id}/faculty`, { method: "POST", body: v }); close(); changed("Teacher assigned"); });
    }, "sm");
  }

  function deptModal(d) {
    modal(`<h2>${d ? "Edit department" : "Add department"}</h2><form id="dmf">
      <div class="field"><label>Department name</label><input name="name" required value="${esc(d?.name || "")}" placeholder="e.g. Cloud Computing"></div>
      <div class="field"><label>Short code</label><input name="code" required maxlength="6" value="${esc(d?.code || "")}" placeholder="e.g. CC (used in roll numbers)"></div>
      <div class="field"><label>Batch modes this department runs</label><div class="daypick" id="dmodes">${["online", "offline"].map((m) => `<label><input type="checkbox" value="${m}" ${String(d?.modes || "online,offline").split(",").includes(m) ? "checked" : ""}><span>${m === "online" ? "Online" : "Offline"}</span></label>`).join("")}</div>
        <div class="small muted" style="margin-top:4px">New batches in this department can only use these modes.</div></div>
      <div class="modal-actions"><button type="button" id="cx">Cancel</button><button class="primary">${icon("check")}${d ? "Save" : "Add department"}</button></div></form>`, (bg, close) => {
      $("#cx", bg).onclick = close;
      adminForm(bg, "#dmf", async (v) => {
        v.modes = $$("#dmodes input", bg).filter((c) => c.checked).map((c) => c.value);
        if (!v.modes.length) return toast("Pick at least one mode.", "error");
        await api(d ? "/api/departments/" + d.id : "/api/departments", { method: d ? "PUT" : "POST", body: v }); close(); changed(d ? "Department updated" : `${v.name} added`);
      });
    }, "sm");
  }

  function importModal() {
    modal(`<h2>Import students</h2>
      <p class="muted">Paste rows from Excel or a CSV file: <b>name, email, batch, roll number, phone</b>. Batch, roll number and phone are optional. Roll numbers are generated when blank.</p>
      <form id="imf">
        <div class="form-grid">
          <div class="field"><label>Batch for rows without one</label><select name="batch_id"><option value="">None (batch column required)</option>${batchOptions()}</select></div>
          <div class="field"><label>Password for everyone (optional)</label><input name="password" placeholder="Blank = a different one each"></div>
        </div>
        <div class="field"><label>Rows</label><textarea name="csv" required rows="8" style="font-family:ui-monospace,Consolas,monospace;font-size:12px" placeholder="name,email,batch\nRiya Sen,riya@student.skillage.in,DM Online 1\nAmit Roy,amit@student.skillage.in"></textarea></div>
        <div id="imr"></div>
        <div class="modal-actions"><button type="button" id="cx">Close</button><button class="primary" id="imgo">${icon("download")}Import</button></div></form>`, (bg, close) => {
      $("#cx", bg).onclick = close;
      adminForm(bg, "#imf", async (v) => {
        // send 50 rows per request (each new account's password takes real time to secure),
        // with a progress bar, so a list of 1,000 never hits the hosting time limit
        const all = v.csv.replace(/\t/g, ",").split(/\r?\n/);
        const header = all.length && /^\s*name\s*,/i.test(all[0]) ? 1 : 0;
        const lines = all.slice(header);
        const CHUNK = 50, r = { created: [], errors: [] };
        const total = lines.filter((x) => x.trim()).length;
        $("#imr", bg).innerHTML = `<div class="progress mb"><i style="width:0%"></i></div><div class="small muted mb" id="imp-n">Importing 0 of ${total}…</div>`;
        for (let i = 0; i < lines.length; i += CHUNK) {
          const part = await api("/api/users/import", { method: "POST", body: { ...v, csv: lines.slice(i, i + CHUNK).join("\n"), line_offset: i + header } });
          r.created.push(...part.created); r.errors.push(...part.errors);
          const done = Math.min(total, r.created.length + r.errors.length);
          if ($(".progress i", bg)) { $(".progress i", bg).style.width = `${total ? (100 * done / total) : 100}%`; $("#imp-n", bg).textContent = `Importing ${done} of ${total}…`; }
        }
        if (r.created.length) S.meta = await api("/api/meta");
        const csv = "name,email,roll_no,password\n" + r.created.map((c) => [c.name, c.email, c.roll_no, c.password].join(",")).join("\n");
        $("#imr", bg).innerHTML = `<div class="${r.errors.length ? "warnbox" : "infobox"} mb"><b>${r.created.length} added</b>${r.errors.length ? `, ${r.errors.length} skipped:` : "."}
          ${r.errors.map((e) => `<div class="small">Line ${e.line}: ${esc(e.error)} <span class="muted">(${esc(e.text)})</span></div>`).join("")}</div>
          ${r.created.length ? `<a class="btn mb" download="skillage-logins.csv" href="data:text/csv;charset=utf-8,${encodeURIComponent(csv)}">${icon("download")}Download login details</a>` : ""}`;
        if (r.created.length) { toast(`${r.created.length} students added`); $("textarea", bg).value = r.errors.map((e) => e.text).join("\n"); }
        $("#cx", bg).onclick = () => { close(); route(); };
      });
    });
  }

  function resetPassword(u) {
    confirmBox(`Reset password for ${u.name}?`, "A new password is generated and they are signed out of other devices.", "Reset password", async () => {
      const r = await api(`/api/users/${u.id}/password`, { method: "POST", body: {} });
      setTimeout(() => credentialsModal("New password", r.email, r.password), 50);
    });
  }

  async function toggleActive(u) {
    if (u.active) {
      confirmBox(`Deactivate ${u.name}?`, u.role === "student" ? "They can no longer sign in and drop out of rankings. Their scores are kept and come back if you reactivate them." : "They can no longer sign in. Their tasks and history are kept.", "Deactivate",
        async () => { await api("/api/users/" + u.id, { method: "PUT", body: { active: false } }); changed(`${u.name} deactivated`); });
    } else {
      try { await api("/api/users/" + u.id, { method: "PUT", body: { active: true } }); changed(`${u.name} reactivated`); } catch (e) { toast(e.message, "error"); }
    }
  }

  const QUICK = [
    ["cap", "Add student", "Enrol one student in a batch", () => studentModal()],
    ["download", "Import students", "Paste a list from Excel", () => importModal()],
    ["layers", "Create batch", "New online or offline batch", () => batchModal()],
    ["badge", "Assign mentor", "Give a batch its mentor", () => mentorModal()],
    ["users", "Add faculty", "New teacher login", () => staffModal(null, "faculty")],
    ["tasks", "Assign teacher", "Who teaches what, where", () => teacherModal()],
    ["spark", "Add mentor", "New mentor login", () => staffModal(null, "mentor")],
    ["dashboard", "Add department", "New department", () => deptModal()],
  ];
  const quickActions = () => `<div class="qa-grid">${QUICK.map((q, i) => `<button class="qa" data-qa="${i}"><span class="qa-i">${icon(q[0])}</span><span><b>${q[1]}</b><small>${q[2]}</small></span></button>`).join("")}</div>`;
  const bindQuick = (root) => $$("[data-qa]", root).forEach((b) => b.onclick = () => QUICK[+b.dataset.qa][3]());

  async function adminDashboard(main, d) {
    const [o, refs] = await Promise.all([api("/api/admin/overview"), api("/api/admin/referrals")]);
    const c = o.counts, h = new Date().getHours();
    const rNew = refs.filter((x) => x.status === "new").length, rEnrolled = refs.filter((x) => x.status === "enrolled").length;
    const rUnpaid = refs.filter((x) => x.status === "enrolled" && !x.paid_at).reduce((a, x) => a + (x.reward || 0), 0);
    const fix = { no_mentor: "Assign mentor", no_faculty: "Assign teacher", no_students: "Add student", idle_faculty: "Assign to batch", idle_mentor: "Give a batch" };
    main.innerHTML = `
      ${tickerHtml(d.announcements)}
      <div class="head"><div><div class="eyebrow">Administration</div><h1>Good ${h < 12 ? "morning" : h < 17 ? "afternoon" : "evening"}, ${esc(S.user.name)}</h1>
        <div class="muted">Set up people, batches and who teaches what. Every dashboard, ranking and report is built from this.</div></div>
        <div class="head-actions">${clockHtml()}</div></div>
      ${quickActions()}
      <div class="kpis">
        ${kpi("cap", "Active students", c.students)}${kpi("users", "Faculty", c.faculty)}${kpi("badge", "Mentors", c.mentors)}
        ${kpi("layers", "Batches", c.batches)}${kpi("dashboard", "Departments", c.departments)}${kpi("alert", "Setup to finish", o.issues.length, o.issues.length > 0)}
      </div>
      <div class="grid g-21">
        <div class="card"><div class="card-h"><h2>${icon("layers")}Batches</h2><span class="spacer"></span><a href="#/manage/batches">Manage batches →</a></div>
          <div class="tablewrap"><table><thead><tr><th>Batch</th><th>Mentor</th><th>Subjects &amp; teachers</th><th class="num">Students</th><th></th></tr></thead><tbody>
          ${o.batches.map((b) => `<tr><td><b>${esc(b.name)}</b> ${badge(b.mode)}<div class="small muted">${esc(b.department_name)} · ${daysText(b.class_days)}</div></td>
            <td>${b.mentor_name ? esc(b.mentor_name) : `<button class="sm" data-am="${b.id}">${icon("plus")}Assign</button>`}</td>
            <td>${(() => { const n = b.subjects.length, ok = b.subjects.filter((x) => x.teachers.length).length; return n ? `<span title="${esc(b.subjects.map((x) => x.subject + ": " + (x.teachers.map((t) => t.faculty_name).join(", ") || "no teacher")).join("\n"))}">${ok}/${n} subjects staffed</span>${ok < n ? ` <button class="sm" data-at="${b.id}">${icon("plus")}Assign</button>` : ""}` : `<button class="sm" data-eb="${b.id}">${icon("plus")}Add subjects</button>`; })()}</td>
            <td class="num">${b.students || `<button class="sm" data-as="${b.id}">${icon("plus")}Add</button>`}</td>
            <td class="num"><button class="sm ghost" data-eb="${b.id}" aria-label="Edit batch">Edit</button></td></tr>`).join("") || `<tr><td colspan="5">${emptyState("No batches yet. Start with Create batch.", "layers")}</td></tr>`}
          </tbody></table></div></div>
        <div class="grid" style="align-content:start">
          <div class="card"><div class="card-h"><h2>${icon("alert")}Setup to finish</h2><span class="badge ${o.issues.length ? "b-pending" : "b-evaluated"}">${o.issues.length || "All set"}</span></div>
            ${o.issues.length ? `<div class="issues">${o.issues.slice(0, 12).map((x, i) => `<div class="list-row"><div class="grow">${esc(x.text)}</div><button class="sm" data-fix="${i}">${fix[x.kind]}</button></div>`).join("")}</div>${o.issues.length > 12 ? `<div class="small muted">+ ${o.issues.length - 12} more</div>` : ""}` : emptyState("Every batch has a mentor, teachers and students.", "check")}</div>
          <div class="card"><div class="card-h"><h2>${icon("gift")}Refer &amp; Earn</h2><span class="spacer"></span><a href="#/manage/referrals">All referrals →</a></div>
            <div class="refer-stats light"><div><b>${rNew}</b>new leads</div><div><b>${rEnrolled}</b>enrolled</div><div><b>${inr(rUnpaid)}</b>to pay</div></div>
            ${refs.slice(0, 3).map((x) => `<div class="list-row"><div class="grow"><b>${esc(x.name)}</b><div class="small muted">by ${esc(x.referrer_name)} · ${fmtDate(x.created_at)}</div></div>${refBadge(x.status)}</div>`).join("") || `<div class="small muted">No referrals yet.</div>`}</div>
          <div class="card"><div class="card-h"><h2>${icon("clock")}Recently added</h2><span class="spacer"></span><a href="#/manage/students">People →</a></div>
            ${o.recent.map((u) => `<div class="list-row"><div class="avatar sm">${esc(initials(u.name))}</div><div class="grow"><b>${esc(u.name)}</b><div class="small muted">${u.batch_name ? esc(u.batch_name) : ""}</div></div>${roleBadge(u.role)}</div>`).join("")}</div>
        </div>
      </div>`;
    tickClock(); startTicker(d.announcements); bindQuick(main);
    const bmap = Object.fromEntries(o.batches.map((b) => [b.id, b]));
    $$("[data-am]", main).forEach((x) => x.onclick = () => mentorModal(x.dataset.am));
    $$("[data-at]", main).forEach((x) => x.onclick = () => teacherModal(x.dataset.at));
    $$("[data-as]", main).forEach((x) => x.onclick = () => studentModal(null, x.dataset.as));
    $$("[data-eb]", main).forEach((x) => x.onclick = () => batchModal(bmap[x.dataset.eb]));
    $$("[data-fix]", main).forEach((x) => x.onclick = () => {
      const it = o.issues[+x.dataset.fix];
      ({ no_mentor: () => mentorModal(it.batch_id), no_faculty: () => teacherModal(it.batch_id, null, it.subject), no_students: () => studentModal(null, it.batch_id),
        idle_faculty: () => teacherModal(null, it.user_id), idle_mentor: () => mentorModal(null, it.user_id) })[it.kind]();
    });
  }

  const MANAGE_TABS = [["students", "Students", "cap"], ["staff", "Faculty & staff", "users"], ["batches", "Batches", "layers"], ["departments", "Departments", "dashboard"], ["referrals", "Referrals", "gift"]];

  async function manage(main, tab) {
    tab = MANAGE_TABS.some((t) => t[0] === tab) ? tab : "students";
    const head = (actions) => `<div class="head"><div><h1>Manage</h1><div class="muted">People, batches and departments. Changes show up on every page straight away.</div></div><div class="row">${actions}</div></div>
      <div class="tabs">${MANAGE_TABS.map(([k, l, ic]) => `<a href="#/manage/${k}" class="${k === tab ? "active" : ""}">${l}</a>`).join("")}</div>`;
    if (tab === "students") return manageStudents(main, head);
    if (tab === "staff") return manageStaff(main, head);
    if (tab === "batches") return manageBatches(main, head);
    if (tab === "referrals") return manageReferrals(main, head);
    return manageDepartments(main, head);
  }

  async function manageStudents(main, head) {
    const qs = new URLSearchParams(location.hash.split("?")[1] || "");
    main.innerHTML = head(`<button id="imp">${icon("download")}Import</button><button class="primary" id="add">${icon("plus")}Add student</button>`) + `
      <div class="card mb"><div class="filters">
        <input id="q" type="search" placeholder="Search name, email or roll number" style="max-width:300px" value="${esc(qs.get("q") || "")}">
        <select id="fb">${batchOptions(qs.get("batch_id") || "", true)}</select>
        <div class="seg" id="fs"><button data-s="1" class="on">Active</button><button data-s="0">Inactive</button><button data-s="">All</button></div>
        </div></div>
      <div class="card"><div class="tablewrap"><table><thead><tr><th>Student</th><th>Roll no.</th><th>Batch</th><th>Phone</th><th>Status</th><th class="num">Actions</th></tr></thead><tbody id="tb"><tr><td colspan="6"><div class="skel" style="height:120px"></div></td></tr></tbody></table></div><div id="pg"></div></div>`;
    let status = "1", page = 1, seq = 0;
    const load = async () => {
      const mine = ++seq;
      const p = new URLSearchParams({ kind: "students", page, per: 50, status });
      if ($("#q").value.trim()) p.set("q", $("#q").value.trim());
      if ($("#fb").value) p.set("batch_id", $("#fb").value);
      const r = await api("/api/admin/users?" + p);
      if (mine !== seq || !$("#tb")) return;  // a newer search already started
      const by = Object.fromEntries(r.items.map((s) => [s.id, s]));
      $("#tb").innerHTML = r.items.map((s) => `<tr><td><a href="#/student/${s.id}">${esc(s.name)}</a><div class="small muted">${esc(s.email)}</div></td>
        <td>${esc(s.roll_no)}</td><td>${esc(s.batch_name)} ${badge(s.mode)}</td><td>${esc(s.phone || "–")}</td><td>${statusBadge(s.active)}</td>
        <td class="num"><div class="acts"><button class="sm" data-e="${s.id}">Edit</button><button class="sm ghost" data-p="${s.id}" title="Reset password">Password</button><button class="sm ghost ${s.active ? "danger" : ""}" data-a="${s.id}">${s.active ? "Deactivate" : "Reactivate"}</button></div></td></tr>`).join("")
        || `<tr><td colspan="6">${emptyState(r.total || $("#q").value ? "No students match." : "No students yet. Add one or import a list.", "cap")}</td></tr>`;
      $("#pg").innerHTML = pagerHtml(r.total, r.page, r.per, "students");
      $$("#pg [data-page]").forEach((b) => b.onclick = () => { page = +b.dataset.page; load(); });
      $$("[data-e]", main).forEach((b) => b.onclick = () => studentModal(by[b.dataset.e]));
      $$("[data-p]", main).forEach((b) => b.onclick = () => resetPassword(by[b.dataset.p]));
      $$("[data-a]", main).forEach((b) => b.onclick = () => toggleActive({ ...by[b.dataset.a], role: "student" }));
    };
    $("#q").oninput = debounce(() => { page = 1; load(); });
    $("#fb").onchange = () => { page = 1; load(); };
    $$("#fs button").forEach((b) => b.onclick = () => { status = b.dataset.s; page = 1; $$("#fs button").forEach((x) => x.classList.toggle("on", x === b)); load(); });
    $("#add").onclick = () => studentModal(null, $("#fb").value);
    $("#imp").onclick = () => importModal();
    load();
  }

  async function manageStaff(main, head) {
    const list = await api("/api/admin/users?kind=staff");
    main.innerHTML = head(`<button id="addm">${icon("plus")}Add mentor</button><button id="addo">${icon("plus")}Add head / admin</button><button class="primary" id="addf">${icon("plus")}Add faculty</button>`) + `
      <div class="card mb"><div class="filters">
        <input id="q" type="search" placeholder="Search name or email" style="max-width:280px">
        <div class="seg" id="fr"><button data-r="" class="on">All</button><button data-r="faculty">Faculty</button><button data-r="mentor">Mentors</button><button data-r="lead">Heads & admins</button></div>
        <label class="check"><input type="checkbox" id="fi"> Show inactive</label>
        <span class="spacer"></span><span class="small muted" id="cnt"></span></div></div>
      <div class="card"><div class="tablewrap"><table><thead><tr><th>Name</th><th>Role</th><th>Department</th><th>Teaches</th><th>Mentors</th><th>Status</th><th class="num">Actions</th></tr></thead><tbody id="tb"></tbody></table></div></div>`;
    let role = "";
    const by = Object.fromEntries(list.map((s) => [s.id, s]));
    const draw = () => {
      const q = $("#q").value.trim().toLowerCase(), inact = $("#fi").checked;
      const rowsF = list.filter((s) => (inact || s.active) && (!role || (role === "lead" ? ["dept_head", "academic_head", "admin"].includes(s.role) : s.role === role)) &&
        (!q || (s.name + " " + s.email).toLowerCase().includes(q)));
      $("#cnt").textContent = `${rowsF.length} people`;
      $("#tb").innerHTML = rowsF.map((s) => `<tr><td><b>${esc(s.name)}</b><div class="small muted">${esc(s.email)}</div></td><td>${roleBadge(s.role)}</td>
        <td>${esc(s.department_name || "–")}</td>
        <td>${["faculty", "mentor"].includes(s.role) ? `<div class="tags">${s.teaches.map((t) => `<span class="tag">${esc(t.batch_name)} · ${esc(t.subject)}</span>`).join("")}<button class="sm ghost" data-t="${s.id}">${icon("plus")}</button></div>` : '<span class="muted">–</span>'}</td>
        <td>${s.role === "mentor" ? (s.mentoring.map((b) => esc(b.name)).join(", ") || `<button class="sm" data-m="${s.id}">${icon("plus")}Give a batch</button>`) : '<span class="muted">–</span>'}</td>
        <td>${statusBadge(s.active)}</td>
        <td class="num"><div class="acts"><button class="sm" data-e="${s.id}">Edit</button><button class="sm ghost" data-p="${s.id}">Password</button>${s.id === S.user.id ? "" : `<button class="sm ghost ${s.active ? "danger" : ""}" data-a="${s.id}">${s.active ? "Deactivate" : "Reactivate"}</button>`}</div></td></tr>`).join("")
        || `<tr><td colspan="7">${emptyState("No one matches.", "users")}</td></tr>`;
      $$("[data-e]").forEach((b) => b.onclick = () => staffModal(by[b.dataset.e]));
      $$("[data-p]").forEach((b) => b.onclick = () => resetPassword(by[b.dataset.p]));
      $$("[data-a]").forEach((b) => b.onclick = () => toggleActive(by[b.dataset.a]));
      $$("[data-t]").forEach((b) => b.onclick = () => teacherModal(null, b.dataset.t));
      $$("[data-m]").forEach((b) => b.onclick = () => mentorModal(null, b.dataset.m));
    };
    $("#q").oninput = draw; $("#fi").onchange = draw;
    $$("#fr button").forEach((b) => b.onclick = () => { role = b.dataset.r; $$("#fr button").forEach((x) => x.classList.toggle("on", x === b)); draw(); });
    $("#addf").onclick = () => staffModal(null, "faculty");
    $("#addm").onclick = () => staffModal(null, "mentor");
    $("#addo").onclick = () => staffModal(null, "dept_head");
    draw();
  }

  async function manageBatches(main, head) {
    const list = await api("/api/admin/batches");
    main.innerHTML = head(`<button id="am">${icon("badge")}Assign mentor</button><button class="primary" id="add">${icon("plus")}Create batch</button>`) + `
      <div class="card mb"><div class="filters"><select id="fd">${deptOptions("", "All departments")}</select><span class="spacer"></span><span class="small muted">${list.length} batches</span></div></div>
      <div class="bgrid" id="bg"></div>`;
    const by = Object.fromEntries(list.map((b) => [b.id, b]));
    const draw = () => {
      const d = $("#fd").value;
      $("#bg").innerHTML = list.filter((b) => !d || String(b.department_id) === d).map((b) => `<div class="card bcard">
        <div class="card-h"><h2>${esc(b.name)}</h2>${badge(b.mode)}<span class="spacer"></span><button class="sm ghost" data-e="${b.id}">Edit</button></div>
        <div class="small muted" style="margin:-8px 0 10px">${esc(b.department_name)}${b.start_date ? " · " + fmtDate(b.start_date) + (b.end_date ? " – " + fmtDate(b.end_date) : "") : ""}</div>
        <div class="daychips">${DAYS.map((d, i) => `<span class="${daysOf(b.class_days).includes(i) ? "on" : ""}">${d}</span>`).join("")}</div>
        <div class="bstats"><div><b>${b.students}</b>students<small>from profiles</small></div><div><b>${b.subjects.length}</b>subjects</div><div><b>${b.tasks}</b>tasks</div></div>
        <h3>Mentor</h3>
        <div class="list-row" style="padding-top:0">${b.mentor_name ? `<div class="avatar sm">${esc(initials(b.mentor_name))}</div><div class="grow">${esc(b.mentor_name)}</div><button class="sm ghost" data-m="${b.id}">Change</button>` : `<div class="grow warn-text">No mentor yet</div><button class="sm primary" data-m="${b.id}">Assign</button>`}</div>
        <h3 style="margin-top:12px">Subjects &amp; teachers</h3>
        ${b.subjects.map((x) => `<div class="list-row"><div class="grow"><b>${esc(x.subject)}</b>${x.teachers.length ? "" : ` <span class="warn-text small">· no teacher</span>`}</div>
          ${x.teachers.map((t) => `<span class="tag">${esc(t.faculty_name)} <button class="tag-x" data-u="${b.id}|${t.faculty_id}|${esc(t.subject)}" title="Remove ${esc(t.faculty_name)}" aria-label="Remove">${icon("x")}</button></span>`).join("")}
          ${x.teachers.length ? "" : `<button class="sm primary" data-ts="${b.id}|${esc(x.subject)}">Assign</button>`}</div>`).join("") || `<div class="small muted mb">No subjects yet. Edit the batch to add them.</div>`}
        <div class="row" style="margin-top:10px"><button class="sm" data-t="${b.id}">${icon("plus")}Teacher</button><button class="sm" data-s="${b.id}">${icon("plus")}Student</button><span class="spacer"></span>
          ${b.students || b.tasks ? "" : `<button class="sm ghost danger" data-d="${b.id}">${icon("trash")}Delete</button>`}</div>
      </div>`).join("") || emptyState("No batches yet.", "layers");
      $$("[data-e]").forEach((x) => x.onclick = () => batchModal(by[x.dataset.e]));
      $$("[data-m]").forEach((x) => x.onclick = () => mentorModal(x.dataset.m));
      $$("[data-t]").forEach((x) => x.onclick = () => teacherModal(x.dataset.t));
      $$("[data-ts]").forEach((x) => x.onclick = () => { const [bid, subj] = x.dataset.ts.split("|"); teacherModal(bid, null, subj); });
      $$("[data-s]").forEach((x) => x.onclick = () => studentModal(null, x.dataset.s));
      $$("[data-u]").forEach((x) => x.onclick = () => {
        const [bid, fid, subject] = x.dataset.u.split("|");
        confirmBox("Remove this teacher from the batch?", `${subject} in ${by[bid].name}. Their past tasks and scores stay.`, "Remove",
          async () => { await api(`/api/batches/${bid}/faculty?faculty_id=${fid}&subject=${encodeURIComponent(subject)}`, { method: "DELETE" }); changed("Teacher removed"); });
      });
      $$("[data-d]").forEach((x) => x.onclick = () => confirmBox(`Delete ${by[x.dataset.d].name}?`, "The batch and its timetable entries are removed.", "Delete",
        async () => { await api("/api/batches/" + x.dataset.d, { method: "DELETE" }); changed("Batch deleted"); }));
    };
    $("#fd").onchange = draw;
    $("#add").onclick = () => batchModal();
    $("#am").onclick = () => mentorModal();
    draw();
  }

  async function manageDepartments(main, head) {
    const [staff, batches] = await Promise.all([api("/api/admin/users?kind=staff"), api("/api/admin/batches")]);
    main.innerHTML = head(`<button class="primary" id="add">${icon("plus")}Add department</button>`) + `
      <div class="card"><div class="tablewrap"><table><thead><tr><th>Department</th><th>Code</th><th>Modes</th><th class="num">Batches</th><th class="num">Students</th><th class="num">Staff</th><th>Head</th><th class="num">Actions</th></tr></thead><tbody>
      ${S.meta.departments.map((d) => {
        const bs = batches.filter((b) => b.department_id === d.id), st = staff.filter((s) => s.department_id === d.id && s.active);
        const headU = st.find((s) => s.role === "dept_head");
        return `<tr><td><b>${esc(d.name)}</b></td><td>${esc(d.code)}</td><td>${String(d.modes || "online,offline").split(",").map((m) => badge(m)).join(" ")}</td><td class="num">${bs.length}</td><td class="num">${bs.reduce((a, b) => a + b.students, 0)}</td><td class="num">${st.length}</td>
          <td>${headU ? esc(headU.name) : '<span class="warn-text">None</span>'}</td>
          <td class="num"><div class="acts"><button class="sm" data-e="${d.id}">Edit</button>${bs.length || st.length ? "" : `<button class="sm ghost danger" data-d="${d.id}">Delete</button>`}</div></td></tr>`;
      }).join("") || `<tr><td colspan="7">${emptyState("No departments yet.", "dashboard")}</td></tr>`}
      </tbody></table></div></div>`;
    const by = Object.fromEntries(S.meta.departments.map((d) => [d.id, d]));
    $("#add").onclick = () => deptModal();
    $$("[data-e]").forEach((x) => x.onclick = () => deptModal(by[x.dataset.e]));
    $$("[data-d]").forEach((x) => x.onclick = () => confirmBox(`Delete ${by[x.dataset.d].name}?`, "This department has no batches or staff.", "Delete",
      async () => { await api("/api/departments/" + x.dataset.d, { method: "DELETE" }); changed("Department deleted"); }));
  }

  // ------------------------------------------------------------ settings
  async function settings(main) {
    const s = S.meta.settings;
    let log = [];
    try { log = await api("/api/assistant/log"); } catch (e) {}
    main.innerHTML = `<div class="head"><div><h1>Settings</h1><div class="muted">Scoring rules for rankings. Changes apply instantly to every report.</div></div></div>
      <div class="grid g2"><div class="card"><div class="card-h"><h2>${icon("gauge")}Score weights</h2></div><form id="sf">
        <div class="form-grid">
          <div class="field"><label>Assignments</label><input name="w_assignment" type="number" step="0.05" value="${s.w_assignment}"></div>
          <div class="field"><label>Class activities (continuous)</label><input name="w_class_activity" type="number" step="0.05" value="${s.w_class_activity}"></div>
          <div class="field"><label>Timeliness</label><input name="w_timeliness" type="number" step="0.05" value="${s.w_timeliness}"></div>
        </div><h3>Cross-batch fairness</h3><div class="form-grid">
          <div class="field"><label>Absolute score weight</label><input name="w_absolute" type="number" step="0.05" value="${s.w_absolute}"></div>
          <div class="field"><label>Batch percentile weight</label><input name="w_percentile" type="number" step="0.05" value="${s.w_percentile}"></div>
        </div><h3>Eligibility & alerts</h3><div class="form-grid">
          <div class="field"><label>Min. evaluated activities</label><input name="min_closed_tasks" type="number" value="${s.min_closed_tasks}"></div>
          <div class="field"><label>Min. completion (0–1)</label><input name="min_completion" type="number" step="0.05" value="${s.min_completion}"></div>
          <div class="field"><label>At-risk below</label><input name="at_risk_below" type="number" value="${s.at_risk_below}"></div>
          <div class="field"><label>Institute name</label><input name="institute_name" value="${esc(s.institute_name)}"></div>
          <div class="field"><label>Refer &amp; Earn reward (₹)</label><input name="referral_reward" type="number" min="0" step="100" value="${esc(s.referral_reward ?? 1000)}"></div>
          <div class="field"><label>Voice questions per person per day</label><input name="ai_daily_limit" type="number" min="0" step="10" value="${esc(s.ai_daily_limit ?? 100)}"><div class="small muted" style="margin-top:4px">0 = no limit</div></div>
        </div><button class="primary">${icon("check")}Save settings</button></form></div>
      <div class="card"><div class="card-h"><h2>${icon("mic")}Voice assistant log</h2></div><div class="tablewrap" style="max-height:480px"><table><thead><tr><th>When</th><th>Who</th><th>Question</th></tr></thead><tbody>
        ${log.map((l) => `<tr><td class="small">${fmtDT(l.created_at)}</td><td>${esc(l.user_name)}</td><td>${esc(l.question)}</td></tr>`).join("") || '<tr><td colspan="3" class="empty">No questions yet.</td></tr>'}</tbody></table></div></div></div>
      <div class="card" style="margin-top:18px"><div class="card-h"><h2>${icon("shield")}Activity log</h2><span class="small muted">Every change made by staff: who, what, when and from where.</span><span class="spacer"></span>
        <input id="aq" type="search" placeholder="Search action or person" style="width:auto;min-width:220px"></div>
        <div class="tablewrap"><table><thead><tr><th>When</th><th>Who</th><th>Action</th><th>Details</th><th>From</th></tr></thead><tbody id="atb"></tbody></table></div><div id="apg"></div></div>`;
    let apage = 1;
    const loadAudit = async () => {
      const p = new URLSearchParams({ page: apage }); if ($("#aq").value.trim()) p.set("q", $("#aq").value.trim());
      const r = await api("/api/admin/audit?" + p);
      if (!$("#atb")) return;
      $("#atb").innerHTML = r.items.map((a) => `<tr><td class="small">${fmtDT(a.created_at)}</td><td>${esc(a.user_name || "–")}${a.user_role ? " " + roleBadge(a.user_role) : ""}</td>
        <td><b>${esc(label(a.action))}</b><div class="small muted">${esc(a.target || "")}</div></td>
        <td class="small muted" style="max-width:360px;overflow-wrap:anywhere">${esc((a.detail || "").slice(0, 160))}</td><td class="small muted">${esc(a.ip || "")}</td></tr>`).join("")
        || `<tr><td colspan="5">${emptyState("No changes recorded yet.", "shield")}</td></tr>`;
      $("#apg").innerHTML = pagerHtml(r.total, r.page, r.per, "changes");
      $$("#apg [data-page]").forEach((b) => b.onclick = () => { apage = +b.dataset.page; loadAudit(); });
    };
    $("#aq").oninput = debounce(() => { apage = 1; loadAudit(); });
    loadAudit();
    $("#sf").onsubmit = (e) => {
      e.preventDefault();
      busy(e.submitter, async () => {
        try { S.meta.settings = await api("/api/settings", { method: "PUT", body: formData(e.target) }); toast("Saved. Rankings recalculated."); } catch (err) { toast(err.message, "error"); }
      });
    };
  }

  // installable app (PWA): the service worker keeps the app shell for quick reopening
  if ("serviceWorker" in navigator && location.protocol !== "file:") {
    window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
  }

  // light auto-refresh: every minute, if the dashboard is open and the person isn't busy with it,
  // re-check its data and redraw only when something actually changed (new announcement, scores...)
  const dashSig = (d) => JSON.stringify([d.stats || (d.me && [d.me.composite, d.me.tasks.length]), (d.announcements || []).map((a) => a.id), (d.upcoming || []).length]);
  setInterval(async () => {
    if (document.hidden || !S.user || S.user.must_change_password || $(".modal-bg")) return;
    if (!/^(#\/dashboard)?$/.test((location.hash || "").split("?")[0])) return;
    const el = document.activeElement;
    if (el && /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
    try {
      const d = await api("/api/dashboard");
      const sig = dashSig(d);
      if (S.dashSig && sig !== S.dashSig) { const y = scrollY; await route(); scrollTo(0, y); }
      S.dashSig = sig;
    } catch (e) { /* offline or signed out: try again next minute */ }
  }, 60000);

  boot();
})();
