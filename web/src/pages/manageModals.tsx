// Forms used by the admin dashboard and the Manage pages (admin + academic head).
import { FormEvent, ReactNode, useMemo, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { useSession, useChanged } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BusyButton, useBusy } from "../components/ui";
import { api, del, formData, post, put } from "../lib/api";
import { BATCH_TYPES, cls, DAYS, daysOf, ROLE_LABEL, TIMING_LABEL } from "../lib/format";
import { Meta } from "../lib/types";

// ------------------------------------------------------------------ option lists
export function BatchOptions({ meta, all = false, departmentId }: { meta: Meta; all?: boolean; departmentId?: number }) {
  return (
    <>
      {all && <option value="">All batches</option>}
      {meta.batches.filter((b) => !departmentId || b.department_id === departmentId).map((b) => (
        <option key={b.id} value={b.id}>
          {b.name} ({b.mode})
        </option>
      ))}
    </>
  );
}
export function DeptOptions({ meta, blank }: { meta: Meta; blank?: string }) {
  return (
    <>
      {blank !== undefined && <option value="">{blank}</option>}
      {meta.departments.map((d) => (
        <option key={d.id} value={d.id}>
          {d.name}
        </option>
      ))}
    </>
  );
}
const MentorOptions = ({ meta }: { meta: Meta }) => (
  <>
    <option value="">No mentor yet</option>
    {/* mentors, and faculty members (a faculty member can also mentor a batch) */}
    {meta.staff
      .filter((s) => s.role === "mentor" || s.role === "faculty")
      .sort((a, b) => (a.role === b.role ? a.name.localeCompare(b.name) : a.role === "mentor" ? -1 : 1))
      .map((s) => (
        <option key={s.id} value={s.id}>
          {s.name}
          {s.role === "faculty" ? " (faculty)" : ""}
        </option>
      ))}
  </>
);
const subjectsOf = (meta: Meta, bid: unknown) => meta.batch_subjects.filter((x) => String(x.batch_id) === String(bid)).map((x) => x.subject);
const teacherOf = (meta: Meta, bid: unknown, subject: string) =>
  meta.faculty_batches.filter((x) => String(x.batch_id) === String(bid) && x.subject === subject).map((x) => x.faculty_name);
// the subjects a teacher can be given in a batch: the batch's modules in its own order (Manage → batch, or Module
// order under Tasks & Evaluation), then the department's other modules (choosing one adds it to the batch)
function subjectChoices(meta: Meta, bid: unknown) {
  const own = (meta.batch_modules || []).filter((m) => String(m.batch_id) === String(bid));
  const subs = own.length ? own.map((m) => m.subject) : subjectsOf(meta, bid);
  const b = meta.batches.find((x) => String(x.id) === String(bid));
  const dept = b ? meta.departments.find((d) => d.id === b.department_id) : undefined;
  const modules = (dept?.subjects || []).map((name, i) => ({ name, n: i + 1 }));
  const lower = subs.map((x) => x.toLowerCase());
  return { subs, own, modules: modules.filter((m) => !lower.includes(m.name.toLowerCase())), dept: dept?.name || "" };
}
function SubjectOptions({ meta, batch, exclude = [] }: { meta: Meta; batch: string; exclude?: string[] }) {
  const choices = subjectChoices(meta, batch);
  const out = exclude.map((x) => x.toLowerCase());
  const { own, dept } = choices;
  const subs = choices.subs.filter((x) => !out.includes(x.toLowerCase()));
  const modules = choices.modules.filter((m) => !out.includes(m.name.toLowerCase()));
  const label = (x: string) => {
    const m = own.find((y) => y.subject.toLowerCase() === x.toLowerCase());
    const t = m ? m.faculty.map((f) => f.name) : teacherOf(meta, batch, x);
    return (m ? `Module ${m.n}: ` : "") + x + (t.length ? " · " + t.join(", ") : " · no teacher yet");
  };
  const bname = meta.batches.find((x) => String(x.id) === String(batch))?.name || "this batch";
  return (
    <>
      {subs.length > 0 && (
        <optgroup label={`Modules of ${bname}`}>
          {subs.map((x) => (
            <option key={x} value={x}>
              {label(x)}
            </option>
          ))}
        </optgroup>
      )}
      {modules.length > 0 && (
        <optgroup label={`Other modules of ${dept} (adds it to ${bname})`}>
          {modules.map((m) => (
            <option key={m.name} value={m.name}>
              {m.name}
            </option>
          ))}
        </optgroup>
      )}
    </>
  );
}
const str = (v: unknown) => (v === null || v === undefined ? "" : String(v));

// shared submit wrapper for admin forms: busy spinner + error toast
function useAdminSubmit(fn: (v: Record<string, any>, f: HTMLFormElement) => Promise<unknown>) {
  const toast = useToast();
  const [busy, run] = useBusy();
  const onSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const f = e.currentTarget;
    run(async () => {
      try {
        await fn(formData(f), f);
      } catch (err: any) {
        toast(err.message, "error");
      }
    });
  };
  return { busy, onSubmit };
}

// reload shared lists (batches, staff, departments) so every page shows the change
function useAfterChange() {
  const toast = useToast();
  const changed = useChanged();
  return async (msg?: string) => {
    await changed(true);
    if (msg) toast(msg);
  };
}

function Actions({ close, busy, children, cancel = "Cancel" }: { close: () => void; busy: boolean; children: ReactNode; cancel?: string }) {
  return (
    <div className="modal-actions">
      <button type="button" onClick={close}>
        {cancel}
      </button>
      <BusyButton busy={busy} className="primary">
        {children}
      </BusyButton>
    </div>
  );
}

// ------------------------------------------------------------------ credentials
export function CredentialsModal({ title, email, password, note, close }: { title: string; email: string; password: string; note?: string; close: () => void }) {
  const toast = useToast();
  const { institute } = useSession();
  return (
    <>
      <h2>{title}</h2>
      <p className="muted">{note || "Share these login details. The password is shown only once."}</p>
      <div className="cred">
        <div>
          <span>Email</span>
          <b>{email}</b>
        </div>
        <div>
          <span>Password</span>
          <b id="cpw">{password}</b>
        </div>
      </div>
      <div className="modal-actions">
        <button
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(`${institute} login\nEmail: ${email}\nPassword: ${password}\nhttp://${location.host}`);
              toast("Copied");
            } catch {
              toast("Copy not allowed here. Select the text instead.", "error");
            }
          }}
        >
          <Icon n="tasks" />
          Copy details
        </button>
        <button className="primary" onClick={close}>
          Done
        </button>
      </div>
    </>
  );
}

function useShowCredentials() {
  const { open } = useModal();
  return (title: string, email: string, password: string) => open((close) => <CredentialsModal title={title} email={email} password={password} close={close} />, "sm");
}

// ------------------------------------------------------------------ student
export function StudentModal({ st, presetBatch, close }: { st?: any; presetBatch?: any; close: () => void }) {
  const { meta } = useSession();
  const after = useAfterChange();
  const creds = useShowCredentials();
  const edit = !!st;
  const { busy, onSubmit } = useAdminSubmit(async (v) => {
    if (edit) {
      await put("/api/users/" + st.id, v);
      close();
      return after("Student updated");
    }
    const r = await post("/api/users", { ...v, role: "student" });
    close();
    await after(`${v.name} added (roll ${r.roll_no})`);
    if (r.generated) creds("Student added", r.email, r.password);
  });
  return (
    <>
      <h2>{edit ? "Edit student" : "Add student"}</h2>
      {!meta.batches.length && <div className="warnbox mb">There are no batches yet. Create a batch first, then add its students.</div>}
      <form onSubmit={onSubmit}>
        <div className="form-grid">
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Full name</label>
            <input name="name" required defaultValue={st?.name || ""} placeholder="e.g. Ananya Gupta" />
          </div>
          <div className="field">
            <label>Email (login)</label>
            <input name="email" type="email" required defaultValue={st?.email || ""} placeholder="name@student.skillage.in" />
          </div>
          <div className="field">
            <label>Phone</label>
            <input name="phone" defaultValue={st?.phone || ""} placeholder="optional" />
          </div>
          <div className="field">
            <label>Batch</label>
            <select name="batch_id" required defaultValue={str(st?.batch_id || presetBatch || "")}>
              <BatchOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label>Roll number</label>
            <input name="roll_no" defaultValue={st?.roll_no || ""} placeholder={edit ? "" : "Leave blank to auto-number"} />
          </div>
          {!edit && (
            <div className="field" style={{ gridColumn: "1/-1" }}>
              <label>Password</label>
              <input name="password" placeholder="Leave blank to generate one" />
            </div>
          )}
        </div>
        {edit && <div className="infobox mb">Moving a student to another batch keeps all their past scores.</div>}
        <Actions close={close} busy={busy}>
          <Icon n="check" />
          {edit ? "Save changes" : "Add student"}
        </Actions>
      </form>
    </>
  );
}

// ------------------------------------------------------------------ staff
const ROLE_HELP: Record<string, string> = {
  faculty: "Faculty see the batches they are assigned to teach, their own tasks and their own report. A faculty member can also be made a batch's mentor (Assign mentor); they then get mentor access too.",
  mentor: "Mentors look after whole batches. Assign batches to them under Batches.",
  dept_head: "Department heads see everything in their department.",
  academic_head: "Academic heads see everything and can manage people and batches.",
  operations: "The Department of Operations sees every department's batches, students, staff, activities, reports and timetable (view only), and sends suggestions to batches and departments.",
  sales_head: "Sales heads see every lead from Refer & Earn and update its status. They don't see students' marks or reports.",
  admin: "Admins can manage everything, including other admins.",
};

export function StaffModal({ u, presetRole = "faculty", close }: { u?: any; presetRole?: string; close: () => void }) {
  const { meta, user } = useSession();
  const toast = useToast();
  const after = useAfterChange();
  const creds = useShowCredentials();
  const edit = !!u;
  const roles = ["faculty", "mentor", "dept_head", "academic_head", "sales_head", "operations"].concat(user.role === "admin" ? ["admin"] : []);
  const [role, setRole] = useState<string>(u?.role || presetRole);
  const teaches = ["faculty", "mentor"].includes(role);
  // faculty / mentors: any number of departments, batch assignments and modules
  const [depts, setDepts] = useState<number[]>(u?.department_ids || (u?.department_id ? [u.department_id] : []));
  const [rows, setRows] = useState<{ batch: string; subjects: string[] }[]>(() => {
    const by: Record<string, string[]> = {};
    (u?.teaches || []).forEach((t: any) => (by[String(t.batch_id)] = [...(by[String(t.batch_id)] || []), t.subject]));
    return Object.entries(by).map(([batch, subjects]) => ({ batch, subjects }));
  });
  const mq = useQuery({ queryKey: ["all-modules"], queryFn: () => api<any[]>("/api/modules") });
  const [mods, setMods] = useState<number[]>((u?.modules || []).map((m: any) => m.id));
  const setRow = (i: number, patch: Partial<{ batch: string; subjects: string[] }>) => setRows(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const { busy, onSubmit } = useAdminSubmit(async (v) => {
    if (teaches) {
      delete v.department_id;
      v.department_ids = depts;
      if (rows.some((r) => r.batch && !r.subjects.length)) throw new Error("Choose at least one subject or module for every batch (or remove the empty row).");
      v.assignments = rows.filter((r) => r.batch).flatMap((r) => r.subjects.map((subject) => ({ batch_id: Number(r.batch), subject })));
      if (mq.data) v.module_ids = mods; // only once the module list has loaded, so nothing is cleared by accident
    }
    if (edit) {
      await put("/api/users/" + u.id, v);
      close();
      return after("Saved");
    }
    const r = await post("/api/users", v);
    close();
    await after(`${v.name} added as ${ROLE_LABEL[v.role].toLowerCase()}`);
    if (r.generated) creds(`${ROLE_LABEL[v.role]} added`, r.email, r.password);
  });
  return (
    <>
      <h2>{edit ? "Edit " + u.name : "Add " + (ROLE_LABEL[presetRole] || "staff").toLowerCase()}</h2>
      <form onSubmit={onSubmit}>
        <div className="form-grid">
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Full name</label>
            <input name="name" required defaultValue={u?.name || ""} />
          </div>
          <div className="field">
            <label>Email (login)</label>
            <input name="email" type="email" required defaultValue={u?.email || ""} placeholder="name@skillage.in" />
          </div>
          <div className="field">
            <label>Phone</label>
            <input name="phone" defaultValue={u?.phone || ""} placeholder="optional" />
          </div>
          <div className="field">
            <label>Role</label>
            <select name="role" value={role} onChange={(e) => setRole(e.target.value)}>
              {roles.map((r) => (
                <option key={r} value={r}>
                  {ROLE_LABEL[r]}
                </option>
              ))}
            </select>
          </div>
          {teaches ? (
            <div className="field">
              <label>Departments</label>
              <div className="tags" style={{ maxWidth: "none" }}>
                {depts.map((id, i) => (
                  <span className="chip-tag" key={id}>
                    {meta.departments.find((d) => d.id === id)?.name || "Department #" + id}
                    {i === 0 && depts.length > 1 && <span className="small muted">&nbsp;(main)</span>}
                    <button type="button" aria-label="Remove department" onClick={() => setDepts(depts.filter((x) => x !== id))}>
                      <Icon n="x" />
                    </button>
                  </span>
                ))}
                <select
                  value=""
                  style={{ width: "auto" }}
                  aria-label="Add a department"
                  onChange={(e) => e.target.value && setDepts([...depts, Number(e.target.value)])}
                >
                  <option value="">{depts.length ? "+ Add department" : "Choose department"}</option>
                  {meta.departments
                    .filter((d) => !depts.includes(d.id))
                    .map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name}
                      </option>
                    ))}
                </select>
              </div>
            </div>
          ) : (
            <div className="field">
              <label>
                Department <span className="muted">{role === "dept_head" ? "(required)" : ""}</span>
              </label>
              <select name="department_id" defaultValue={str(u?.department_id || "")}>
                <DeptOptions meta={meta} blank="None" />
              </select>
            </div>
          )}
          {!edit && (
            <>
              <div className="field" style={{ gridColumn: "1/-1" }}>
                <label>Password</label>
                <input name="password" placeholder="Leave blank to generate one" />
              </div>
            </>
          )}
          {teaches && (
            <div style={{ gridColumn: "1/-1" }}>
              <h3 style={{ marginTop: 4 }}>Batches &amp; subjects</h3>
              <div className="assign-list">
                {rows.map((r, i) => {
                  const ch = subjectChoices(meta, r.batch);
                  const left = ch.subs.length + ch.modules.length - r.subjects.length;
                  const numbered = (x: string) => {
                    const m = ch.own.find((y) => y.subject.toLowerCase() === x.toLowerCase());
                    return m ? `Module ${m.n}: ${x}` : x;
                  };
                  return (
                    <div className="assign-row" key={i}>
                      <select
                        value={r.batch}
                        aria-label={`Batch ${i + 1}`}
                        onChange={(e) => {
                          const other = rows.findIndex((x, j) => j !== i && x.batch === e.target.value);
                          if (other >= 0) return toast("That batch is already listed. Add more subjects or modules to its row.", "error");
                          setRow(i, { batch: e.target.value, subjects: [] });
                        }}
                      >
                        <option value="">Choose batch</option>
                        <BatchOptions meta={meta} />
                      </select>
                      <div className="tags assign-subjects">
                        {r.subjects.map((x) => (
                          <span className="chip-tag" key={x}>
                            {numbered(x)}
                            <button type="button" aria-label={`Remove ${x}`} onClick={() => setRow(i, { subjects: r.subjects.filter((y) => y !== x) })}>
                              <Icon n="x" />
                            </button>
                          </span>
                        ))}
                        <select
                          value=""
                          aria-label={`Subjects for batch ${i + 1}`}
                          disabled={!r.batch || left <= 0}
                          style={{ width: "auto" }}
                          onChange={(e) => e.target.value && setRow(i, { subjects: [...r.subjects, e.target.value] })}
                        >
                          <option value="">
                            {!r.batch ? "Choose a batch first" : left > 0 ? (r.subjects.length ? "+ Add another subject or module" : "Choose subjects / modules") : "All added"}
                          </option>
                          {!!r.batch && <SubjectOptions meta={meta} batch={r.batch} exclude={r.subjects} />}
                        </select>
                      </div>
                      <button type="button" className="sm ghost" aria-label={`Remove batch ${i + 1}`} onClick={() => setRows(rows.filter((_, j) => j !== i))}>
                        <Icon n="x" />
                      </button>
                    </div>
                  );
                })}
              </div>
              <button type="button" className="sm" onClick={() => setRows([...rows, { batch: "", subjects: [] }])}>
                <Icon n="plus" />
                {rows.length ? "Add another batch" : "Add a batch"}
              </button>
              <div className="small muted" style={{ marginTop: 4 }}>
                Any number of batches, in any department, and any number of subjects or modules in each. Modules chosen here are also added to their modules.
              </div>
              <h3 style={{ marginTop: 14 }}>Modules</h3>
              {mq.isLoading ? (
                <div className="small muted">Loading modules…</div>
              ) : mq.data?.length ? (
                <div className="mod-pick">
                  {[...new Set(mq.data.map((m) => m.department_name))].map((dn) => (
                    <div key={dn}>
                      <div className="small muted">
                        <b>{dn}</b>
                      </div>
                      {mq.data!
                        .filter((m) => m.department_name === dn)
                        .map((m) => (
                          <label className="checkline" key={m.id}>
                            <input type="checkbox" checked={mods.includes(m.id)} onChange={(e) => setMods(e.target.checked ? [...mods, m.id] : mods.filter((x) => x !== m.id))} />
                            <span>
                              Module {m.number}: {m.name}
                            </span>
                          </label>
                        ))}
                    </div>
                  ))}
                </div>
              ) : (
                <div className="small muted">No modules yet. Add them on a department's Modules page.</div>
              )}
            </div>
          )}
        </div>
        <div className="infobox mb">{ROLE_HELP[role]}</div>
        <Actions close={close} busy={busy}>
          <Icon n="check" />
          {edit ? "Save changes" : "Add"}
        </Actions>
      </form>
    </>
  );
}

// ------------------------------------------------------------------ batch
export function BatchModal({ b, close }: { b?: any; close: () => void }) {
  const { meta } = useSession();
  const toast = useToast();
  const after = useAfterChange();
  const [busy, run] = useBusy();
  const edit = !!b;
  const [days, setDays] = useState<number[]>(edit ? daysOf(b.class_days) : [0, 1, 2, 3, 4]);
  const deptSubjects = (id: string) => meta.departments.find((x) => String(x.id) === id)?.subjects || [];
  const [dept, setDept] = useState<string>(str(b?.department_id || meta.departments[0]?.id || ""));
  // a new batch starts with its department's subjects
  const [subjects, setSubjects] = useState<string[]>(edit ? (b.subjects ? b.subjects.map((x: any) => x.subject) : subjectsOf(meta, b.id)) : deptSubjects(dept));
  const [mode, setModeRaw] = useState<string>(b?.mode || "offline");
  const [timing, setTiming] = useState<string>(b?.timing || "full_day");
  // teachers per subject, edited here and saved with the batch
  const origTeach = useMemo(() => {
    const t: Record<string, number[]> = {};
    if (edit) meta.faculty_batches.filter((x) => x.batch_id === b.id).forEach((x) => (t[x.subject] = [...(t[x.subject] || []), x.faculty_id]));
    return t;
  }, [edit, meta, b]);
  const [teach, setTeach] = useState<Record<string, number[]>>(origTeach);
  const teachers = meta.staff.filter((x) => x.role === "faculty" || x.role === "mentor");
  const staffName = (id: number) => meta.staff.find((x) => x.id === id)?.name || "Teacher #" + id;
  const batchType = BATCH_TYPES.find((t) => t.days.join(",") === [...days].sort().join(",") && t.timing === timing)?.k || "custom";
  const subjIn = useRef<HTMLInputElement>(null);
  const count = edit ? b.students ?? meta.batches.find((x) => x.id === b.id)?.students ?? 0 : 0;
  const locked = new Set(Object.entries(teach).filter(([, ids]) => ids.length).map(([x]) => x));
  const dep = meta.departments.find((x) => String(x.id) === dept);
  const okModes = String(dep?.modes || "online,offline").split(",");
  const effMode = okModes.includes(mode) ? mode : okModes[0];
  const sugg = useMemo(() => {
    const same = meta.batches.filter((x) => String(x.department_id) === dept).map((x) => x.id);
    return [...new Set([...deptSubjects(dept), ...meta.batch_subjects.filter((x) => same.includes(x.batch_id)).map((x) => x.subject)])];
  }, [meta, dept]);

  const addSubj = (list = subjects): string[] => {
    const el = subjIn.current!;
    const next = [...list];
    el.value
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean)
      .forEach((x) => {
        if (!next.some((y) => y.toLowerCase() === x.toLowerCase())) next.push(x);
      });
    el.value = "";
    setSubjects(next);
    return next;
  };

  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const subs = addSubj();
    const v = formData(e.currentTarget);
    v.mode = effMode;
    v.class_days = [...days].sort();
    v.timing = timing;
    v.subjects = subs;
    if (!String(v.name).trim()) return toast("Enter a batch name.", "error");
    if (!v.class_days.length) return toast("Pick at least one class day.", "error");
    if (!v.subjects.length) return toast("Add at least one subject.", "error");
    const pairs = (t: Record<string, number[]>) => Object.entries(t).flatMap(([subject, ids]) => ids.map((id) => subject + "\u0000" + id));
    const before = new Set(pairs(origTeach));
    const now = new Set(pairs(teach).filter((p) => subs.includes(p.split("\u0000")[0])));
    const removed = [...before].filter((p) => !now.has(p));
    const added = [...now].filter((p) => !before.has(p));
    run(async () => {
      try {
        let id = b?.id;
        if (edit) {
          for (const p of removed) {
            const [subject, fid] = p.split("\u0000");
            await del(`/api/batches/${id}/faculty?faculty_id=${fid}&subject=${encodeURIComponent(subject)}`);
          }
          await put("/api/batches/" + id, v);
        } else {
          id = (await post("/api/batches", v)).id;
        }
        for (const p of added) {
          const [subject, fid] = p.split("\u0000");
          await post(`/api/batches/${id}/faculty`, { faculty_id: Number(fid), subject });
        }
        close();
        const missing = subs.filter((x) => !(teach[x] || []).length).length;
        after(edit ? "Batch updated" : `${v.name} created.` + (missing ? ` ${missing} subject${missing > 1 ? "s" : ""} still need a teacher.` : " Next: add students."));
      } catch (err: any) {
        toast(err.message, "error");
        after();
      }
    });
  };

  return (
    <>
      <h2>{edit ? "Edit " + b.name : "Create batch"}</h2>
      {!meta.departments.length && <div className="warnbox mb">There are no departments yet. Add a department first (Manage → Departments).</div>}
      <form onSubmit={submit} noValidate>
        <div className="form-grid">
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Batch name</label>
            <input name="name" required defaultValue={b?.name || ""} placeholder="e.g. DM Online 2" />
          </div>
          <div className="field">
            <label>Department</label>
            <select
              name="department_id"
              required
              value={dept}
              onChange={(e) => {
                // a new batch's subjects follow the department, unless they were already changed by hand
                if (!edit && subjects.join("|") === deptSubjects(dept).join("|")) setSubjects(deptSubjects(e.target.value));
                setDept(e.target.value);
              }}
            >
              <DeptOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label>Mode</label>
            <div className="seg" id="modeSeg">
              {[
                ["offline", "users", "Offline"],
                ["online", "spark", "Online"],
              ].map(([m, ic, l]) => {
                const allowed = okModes.includes(m);
                return (
                  <button
                    key={m}
                    type="button"
                    className={cls(effMode === m && "on")}
                    disabled={!allowed}
                    title={allowed ? "" : `${dep ? dep.name : "This department"} doesn't run ${m} batches`}
                    onClick={() => setModeRaw(m)}
                  >
                    <Icon n={ic} />
                    {l}
                  </button>
                );
              })}
            </div>
            <div className="small muted" style={{ marginTop: 4 }}>
              {okModes.length === 1 && dep ? `${dep.name} runs ${okModes[0]} batches only.` : ""}
            </div>
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Batch type</label>
            <div className="seg">
              {BATCH_TYPES.map((t) => (
                <button
                  key={t.k}
                  type="button"
                  className={cls(batchType === t.k && "on")}
                  onClick={() => {
                    setDays(t.days);
                    setTiming(t.timing);
                  }}
                >
                  {t.l}
                </button>
              ))}
              <button type="button" className={cls(batchType === "custom" && "on")} disabled title="Pick the days and timing below">
                Custom
              </button>
            </div>
          </div>
          <div className="field">
            <label>Class days</label>
            <div className="daypick">
              {DAYS.map((d, i) => (
                <label key={d}>
                  <input type="checkbox" checked={days.includes(i)} onChange={(e) => setDays(e.target.checked ? [...days, i] : days.filter((x) => x !== i))} />
                  <span>{d}</span>
                </label>
              ))}
            </div>
          </div>
          <div className="field">
            <label>Timing</label>
            <div className="seg">
              {Object.entries(TIMING_LABEL).map(([k, l]) => (
                <button key={k} type="button" className={cls(timing === k && "on")} onClick={() => setTiming(k)}>
                  {l}
                </button>
              ))}
            </div>
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Subjects taught in this batch</label>
            <div className="chipin" onClick={() => subjIn.current?.focus()}>
              <span id="subjChips">
                {subjects.map((x, k) => (
                  <span className="chip-tag" key={x}>
                    {x}
                    {locked.has(x) ? (
                      <i title="A teacher is assigned">
                        <Icon n="users" />
                      </i>
                    ) : (
                      <button type="button" aria-label={`Remove ${x}`} onClick={() => setSubjects(subjects.filter((_, j) => j !== k))}>
                        <Icon n="x" />
                      </button>
                    )}
                  </span>
                ))}
              </span>
              <input
                ref={subjIn}
                list="subjSug"
                placeholder="Type a subject and press Enter"
                onBlur={() => addSubj()}
                onKeyDown={(e) => {
                  if (e.key === "Enter" || e.key === ",") {
                    e.preventDefault();
                    addSubj();
                  }
                }}
                onChange={(e) => {
                  // picking a suggestion from the list adds it straight away
                  if ((e.nativeEvent as InputEvent).inputType === undefined || (e.nativeEvent as InputEvent).inputType === "insertReplacementText") addSubj();
                }}
              />
            </div>
            <datalist id="subjSug">
              {sugg.map((x) => (
                <option key={x} value={x} />
              ))}
            </datalist>
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Teachers</label>
            {subjects.length ? (
              <div className="teach-grid">
                {subjects.map((x) => {
                  const ids = teach[x] || [];
                  return (
                    <div className="teach-row" key={x}>
                      <b>{x}</b>
                      <div className="tags">
                        {ids.map((id) => (
                          <span className="chip-tag" key={id}>
                            {staffName(id)}
                            <button type="button" aria-label={`Remove ${staffName(id)} from ${x}`} onClick={() => setTeach({ ...teach, [x]: ids.filter((y) => y !== id) })}>
                              <Icon n="x" />
                            </button>
                          </span>
                        ))}
                        <select
                          value=""
                          aria-label={`Add a teacher for ${x}`}
                          style={{ width: "auto" }}
                          onChange={(e) => e.target.value && setTeach({ ...teach, [x]: [...ids, Number(e.target.value)] })}
                        >
                          <option value="">{ids.length ? "+ Add another" : "Choose a teacher"}</option>
                          {teachers
                            .filter((t) => !ids.includes(t.id))
                            .map((t) => (
                              <option key={t.id} value={t.id}>
                                {t.name}
                                {t.role === "mentor" ? " (mentor)" : ""}
                              </option>
                            ))}
                        </select>
                      </div>
                    </div>
                  );
                })}
              </div>
            ) : (
              <div className="small muted">Add subjects first, then choose who teaches each one.</div>
            )}
            {!teachers.length && <div className="small muted">There are no faculty yet. Add faculty under Faculty &amp; staff.</div>}
          </div>
          <div className="field" style={{ gridColumn: "1/-1" }}>
            <label>Mentor</label>
            <select name="mentor_id" defaultValue={str(b?.mentor_id || "")}>
              <MentorOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label>Start date</label>
            <input name="start_date" type="date" defaultValue={b?.start_date || ""} />
          </div>
          <div className="field">
            <label>End date</label>
            <input name="end_date" type="date" defaultValue={b?.end_date || ""} />
          </div>
        </div>
        <div className="infobox mb">
          <Icon n="users" />{" "}
          <b>Students: {count}.</b> This number isn't entered here. It is counted from the student profiles enrolled in this batch (Add student / Import students).
        </div>
        <Actions close={close} busy={busy}>
          <Icon n="check" />
          {edit ? "Save changes" : "Create batch"}
        </Actions>
      </form>
    </>
  );
}

// ------------------------------------------------------------------ mentor / teacher
export function MentorModal({ batchId, mentorId, close }: { batchId?: any; mentorId?: any; close: () => void }) {
  const { meta } = useSession();
  const toast = useToast();
  const after = useAfterChange();
  const sorted = [...meta.batches].sort((a, b) => (a.mentor_id ? 1 : 0) - (b.mentor_id ? 1 : 0));
  const { busy, onSubmit } = useAdminSubmit(async (v) => {
    if (!v.mentor_id) return toast("Choose a mentor.", "error");
    await put("/api/batches/" + v.batch_id, { mentor_id: v.mentor_id });
    close();
    after("Mentor assigned");
  });
  return (
    <>
      <h2>Assign mentor</h2>
      <form onSubmit={onSubmit}>
        <div className="field">
          <label>Batch</label>
          <select name="batch_id" defaultValue={str(batchId ?? sorted[0]?.id)}>
            {sorted.map((b) => (
              <option key={b.id} value={b.id}>
                {b.name}
                {b.mentor_name ? " · now " + b.mentor_name : " · no mentor"}
              </option>
            ))}
          </select>
        </div>
        <div className="field">
          <label>Mentor</label>
          <select name="mentor_id" required defaultValue={str(mentorId || "")}>
            <MentorOptions meta={meta} />
          </select>
        </div>
        {!meta.staff.length && <div className="warnbox">There are no mentors or faculty yet. Add one first.</div>}
        <Actions close={close} busy={busy}>
          <Icon n="check" />
          Assign
        </Actions>
      </form>
    </>
  );
}

export function TeacherModal({ batchId, facultyId, subject, close }: { batchId?: any; facultyId?: any; subject?: string | null; close: () => void }) {
  const { meta } = useSession();
  const after = useAfterChange();
  const [batch, setBatch] = useState<string>(str(batchId || meta.batches[0]?.id || ""));
  const [wanted, setWanted] = useState<string | null | undefined>(subject);
  const choices = subjectChoices(meta, batch);
  const list = [...choices.subs, ...choices.modules.map((m) => m.name)];
  const openSubj = choices.subs.filter((x) => !teacherOf(meta, batch, x).length);
  const pick = wanted && list.includes(wanted) ? wanted : openSubj[0] || list[0];
  const { busy, onSubmit } = useAdminSubmit(async (v) => {
    await post(`/api/batches/${v.batch_id}/faculty`, v);
    close();
    after("Teacher assigned");
  });
  return (
    <>
      <h2>Assign teacher to a subject</h2>
      {!meta.batches.length && <div className="warnbox mb">There are no batches yet. Create a batch first.</div>}
      {!!meta.batches.length && !meta.staff.length && <div className="warnbox mb">There are no faculty or mentors yet. Add a faculty member first.</div>}
      <form onSubmit={onSubmit}>
        <div className="field">
          <label>Batch</label>
          <select
            name="batch_id"
            required
            value={batch}
            onChange={(e) => {
              setWanted(null);
              setBatch(e.target.value);
            }}
          >
            <BatchOptions meta={meta} />
          </select>
        </div>
        <div className="field">
          <label>Subject</label>
          <select name="subject" required key={batch} defaultValue={pick}>
            {list.length ? <SubjectOptions meta={meta} batch={batch} /> : <option value="">This batch has no subjects or modules yet</option>}
          </select>
          <div className="small muted" style={{ marginTop: 4 }}>
            {list.length ? (
              "The batch's subjects, then its department's modules. Choosing a module adds it to the batch."
            ) : (
              <span className="warn-text">Edit the batch to add subjects, or add modules to its department.</span>
            )}
          </div>
        </div>
        <div className="field">
          <label>Teacher</label>
          <select name="faculty_id" required defaultValue={str(facultyId || meta.staff[0]?.id || "")}>
            {meta.staff.map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} ({ROLE_LABEL[s.role]})
              </option>
            ))}
          </select>
        </div>
        <Actions close={close} busy={busy}>
          <Icon n="check" />
          Assign
        </Actions>
      </form>
    </>
  );
}

// ------------------------------------------------------------------ department
/** Subjects typed as chips: Enter or comma adds one. */
function SubjectChips({ value, onChange, suggest = [] }: { value: string[]; onChange: (v: string[]) => void; suggest?: string[] }) {
  const ref = useRef<HTMLInputElement>(null);
  const add = () => {
    const el = ref.current!;
    const next = [...value];
    el.value
      .split(",")
      .map((x) => x.trim())
      .filter(Boolean)
      .forEach((x) => {
        if (!next.some((y) => y.toLowerCase() === x.toLowerCase())) next.push(x);
      });
    el.value = "";
    onChange(next);
    return next;
  };
  return (
    <>
      <div className="chipin" onClick={() => ref.current?.focus()}>
        <span>
          {value.map((x, k) => (
            <span className="chip-tag" key={x}>
              {x}
              <button type="button" aria-label={`Remove ${x}`} onClick={() => onChange(value.filter((_, j) => j !== k))}>
                <Icon n="x" />
              </button>
            </span>
          ))}
        </span>
        <input
          ref={ref}
          list="deptSubjSug"
          placeholder="Type a subject and press Enter"
          aria-label="Add a subject"
          onBlur={add}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === ",") {
              e.preventDefault();
              add();
            }
          }}
        />
      </div>
      <datalist id="deptSubjSug">
        {suggest.filter((x) => !value.includes(x)).map((x) => (
          <option key={x} value={x} />
        ))}
      </datalist>
    </>
  );
}

export function DeptModal({ d, close }: { d?: any; close: () => void }) {
  const { meta } = useSession();
  const toast = useToast();
  const after = useAfterChange();
  const [modes, setModes] = useState<string[]>(String(d?.modes || "online,offline").split(","));
  const [subjects, setSubjects] = useState<string[]>(d?.subjects || []);
  const sq = useQuery({ queryKey: ["admin-staff"], queryFn: () => api<any[]>("/api/admin/users?kind=staff") });
  const staff: any[] = sq.data || [];
  const current = useMemo(() => (d ? staff.filter((s) => s.active && s.role === "dept_head" && s.department_id === d.id).map((s) => s.id) : []), [staff, d]);
  const [heads, setHeads] = useState<number[] | null>(null); // null = not changed yet
  const chosen = heads ?? current;
  const person = (id: number) => staff.find((s) => s.id === id);
  const deptName = (id: number) => meta.departments.find((x) => x.id === id)?.name || "another department";
  // subjects already used by this department's batches, offered as suggestions
  const used = useMemo(() => {
    const ids = new Set(meta.batches.filter((b) => d && b.department_id === d.id).map((b) => b.id));
    return [...new Set(meta.batch_subjects.filter((x) => ids.has(x.batch_id)).map((x) => x.subject))].sort();
  }, [meta, d]);
  const { busy, onSubmit } = useAdminSubmit(async (v) => {
    v.modes = ["online", "offline"].filter((m) => modes.includes(m));
    if (!v.modes.length) return toast("Pick at least one mode.", "error");
    if (!d) v.subjects = subjects; // after that, modules are managed on the Modules page
    if (heads !== null) v.head_ids = heads;
    if (d) await put("/api/departments/" + d.id, v);
    else await post("/api/departments", v);
    close();
    after(d ? "Department updated" : `${v.name} added`);
  });
  const options = staff
    .filter((s) => s.active && ["dept_head", "faculty", "mentor"].includes(s.role) && !chosen.includes(s.id))
    .sort((a, b) => a.name.localeCompare(b.name));
  return (
    <>
      <h2>{d ? "Edit department" : "Add department"}</h2>
      <form onSubmit={onSubmit}>
        <div className="field">
          <label>Department name</label>
          <input name="name" required defaultValue={d?.name || ""} placeholder="e.g. Cloud Computing" />
        </div>
        <div className="field">
          <label>Short code</label>
          <input name="code" required maxLength={6} defaultValue={d?.code || ""} placeholder="e.g. CC (used in roll numbers)" />
        </div>
        <div className="field">
          <label>Batch modes this department runs</label>
          <div className="daypick">
            {["online", "offline"].map((m) => (
              <label key={m}>
                <input type="checkbox" checked={modes.includes(m)} onChange={(e) => setModes(e.target.checked ? [...modes, m] : modes.filter((x) => x !== m))} />
                <span>{m === "online" ? "Online" : "Offline"}</span>
              </label>
            ))}
          </div>
          <div className="small muted" style={{ marginTop: 4 }}>
            New batches in this department can only use these modes.
          </div>
        </div>
        <div className="field">
          <label>Department head</label>
          <div className="tags" style={{ maxWidth: "none" }}>
            {chosen.map((id) => {
              const p = person(id);
              const was = current.includes(id);
              return (
                <span className="chip-tag" key={id}>
                  {p ? p.name : "…"}
                  {p && !was && p.role !== "dept_head" && <span className="small muted">&nbsp;(becomes department head)</span>}
                  {p && !was && p.role === "dept_head" && p.department_id && <span className="small muted">&nbsp;(moves from {deptName(p.department_id)})</span>}
                  <button type="button" aria-label={`Remove ${p ? p.name : "head"}`} onClick={() => setHeads(chosen.filter((x) => x !== id))}>
                    <Icon n="x" />
                  </button>
                </span>
              );
            })}
            <select
              value=""
              aria-label="Add a department head"
              style={{ width: "auto" }}
              disabled={sq.isLoading}
              onChange={(e) => e.target.value && setHeads([...chosen, Number(e.target.value)])}
            >
              <option value="">{chosen.length ? "+ Add another head" : "Choose the head"}</option>
              {options.map((s) => (
                <option key={s.id} value={s.id} disabled={s.mentoring.length > 0}>
                  {s.name} ({s.role === "dept_head" ? "head of " + deptName(s.department_id) : s.role === "mentor" ? "mentor" : "faculty"}
                  {s.mentoring.length ? ", mentors a batch" : ""})
                </option>
              ))}
            </select>
          </div>
          {current.filter((id) => !chosen.includes(id)).length > 0 && (
            <div className="warnbox" style={{ marginTop: 6 }}>
              {current
                .filter((id) => !chosen.includes(id))
                .map((id) => person(id)?.name)
                .join(", ")}{" "}
              will no longer be department head and becomes faculty in this department.
            </div>
          )}
          <div className="small muted" style={{ marginTop: 4 }}>
            The head sees everything in this department and receives its suggestions. A faculty member or mentor chosen here becomes department head.
          </div>
        </div>
        <div className="field">
          <label>Modules</label>
          {d ? (
            <div>
              {subjects.length ? (
                <ol className="mod-list">
                  {subjects.map((x) => (
                    <li key={x}>{x}</li>
                  ))}
                </ol>
              ) : (
                <span className="muted">No modules yet.</span>
              )}
              <Link to={`/modules/${d.id}`} onClick={close}>
                Add, edit or assign faculty to modules →
              </Link>
            </div>
          ) : (
            <SubjectChips value={subjects} onChange={setSubjects} suggest={used} />
          )}
          <div className="small muted" style={{ marginTop: 4 }}>
            The department's syllabus. New batches in this department start with these modules as their subjects.
          </div>
        </div>
        <Actions close={close} busy={busy}>
          <Icon n="check" />
          {d ? "Save" : "Add department"}
        </Actions>
      </form>
    </>
  );
}

// ------------------------------------------------------------------ import
export function ImportModal({ close }: { close: () => void }) {
  const { meta } = useSession();
  const toast = useToast();
  const changed = useChanged();
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [result, setResult] = useState<{ created: any[]; errors: any[] } | null>(null);
  const text = useRef<HTMLTextAreaElement>(null);
  const finish = () => {
    close();
    changed(true);
  };
  const { busy, onSubmit } = useAdminSubmit(async (v) => {
    // send 50 rows per request (each new account's password takes real time to secure),
    // with a progress bar, so a list of 1,000 never hits the hosting time limit
    const all = String(v.csv).replace(/\t/g, ",").split(/\r?\n/);
    const header = all.length && /^\s*name\s*,/i.test(all[0]) ? 1 : 0;
    const lines = all.slice(header);
    const CHUNK = 50,
      r = { created: [] as any[], errors: [] as any[] };
    const total = lines.filter((x) => x.trim()).length;
    setResult(null);
    setProgress({ done: 0, total });
    for (let i = 0; i < lines.length; i += CHUNK) {
      const part = await post("/api/users/import", { ...v, csv: lines.slice(i, i + CHUNK).join("\n"), line_offset: i + header });
      r.created.push(...part.created);
      r.errors.push(...part.errors);
      setProgress({ done: Math.min(total, r.created.length + r.errors.length), total });
    }
    setProgress(null);
    setResult(r);
    if (r.created.length) {
      await changed(true);
      toast(`${r.created.length} students added`);
      if (text.current) text.current.value = r.errors.map((e) => e.text).join("\n");
    }
  });
  const csv = result ? "name,email,roll_no,password\n" + result.created.map((c) => [c.name, c.email, c.roll_no, c.password].join(",")).join("\n") : "";
  return (
    <>
      <h2>Import students</h2>
      {!meta.batches.length && <div className="warnbox mb">There are no batches yet. Create the batches first; each row needs one.</div>}
      <p className="muted">
        Paste rows from Excel or a CSV file: <b>name, email, batch, roll number, phone</b>. Batch, roll number and phone are optional. Roll numbers are generated when blank.
      </p>
      <form onSubmit={onSubmit}>
        <div className="form-grid">
          <div className="field">
            <label>Batch for rows without one</label>
            <select name="batch_id">
              <option value="">None (batch column required)</option>
              <BatchOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label>Password for everyone (optional)</label>
            <input name="password" placeholder="Blank = a different one each" />
          </div>
        </div>
        <div className="field">
          <label>Rows</label>
          <textarea
            ref={text}
            name="csv"
            required
            rows={8}
            style={{ fontFamily: "ui-monospace,Consolas,monospace", fontSize: 12 }}
            placeholder={"name,email,batch\nRiya Sen,riya@student.skillage.in,DM Online 1\nAmit Roy,amit@student.skillage.in"}
          />
        </div>
        <div>
          {progress && (
            <>
              <div className="progress mb">
                <i style={{ width: `${progress.total ? (100 * progress.done) / progress.total : 100}%` }} />
              </div>
              <div className="small muted mb">
                Importing {progress.done} of {progress.total}…
              </div>
            </>
          )}
          {result && (
            <>
              <div className={(result.errors.length ? "warnbox" : "infobox") + " mb"}>
                <b>{result.created.length} added</b>
                {result.errors.length ? `, ${result.errors.length} skipped:` : "."}
                {result.errors.map((e, i) => (
                  <div className="small" key={i}>
                    Line {e.line}: {e.error} <span className="muted">({e.text})</span>
                  </div>
                ))}
              </div>
              {result.created.length > 0 && (
                <a className="btn mb" download="skillage-logins.csv" href={`data:text/csv;charset=utf-8,${encodeURIComponent(csv)}`}>
                  <Icon n="download" />
                  Download login details
                </a>
              )}
            </>
          )}
        </div>
        <Actions close={result ? finish : close} busy={busy} cancel="Close">
          <Icon n="download" />
          Import
        </Actions>
      </form>
    </>
  );
}

// ------------------------------------------------------------------ account actions
export function useAccountActions() {
  const { confirm } = useModal();
  const toast = useToast();
  const after = useAfterChange();
  const creds = useShowCredentials();
  return {
    resetPassword: (u: any) =>
      confirm(`Reset password for ${u.name}?`, "A new password is generated and they are signed out of other devices.", "Reset password", async () => {
        const r = await post(`/api/users/${u.id}/password`, {});
        setTimeout(() => creds("New password", r.email, r.password), 50);
      }),
    resetPhone: (u: any) =>
      confirm(
        `Reset ${u.name}'s phone?`,
        "Their registered phone is forgotten. The next phone they open Scan QR on becomes theirs. Their attendance is not changed.",
        "Reset phone",
        async () => {
          await post(`/api/students/${u.id}/reset-device`, {});
          await after(`${u.name} can now register a new phone.`);
        },
      ),
    toggleActive: async (u: any) => {
      if (u.active) {
        confirm(
          `Deactivate ${u.name}?`,
          u.role === "student"
            ? "They can no longer sign in and drop out of rankings. Their scores are kept and come back if you reactivate them."
            : "They can no longer sign in. Their tasks and history are kept.",
          "Deactivate",
          async () => {
            await put("/api/users/" + u.id, { active: false });
            after(`${u.name} deactivated`);
          },
        );
      } else {
        try {
          await put("/api/users/" + u.id, { active: true });
          after(`${u.name} reactivated`);
        } catch (e: any) {
          toast(e.message, "error");
        }
      }
    },
  };
}

// ------------------------------------------------------------------ quick actions (admin dashboard)
export function QuickActions() {
  const { open } = useModal();
  const QUICK: [string, string, string, () => void][] = [
    ["cap", "Add student", "Enrol one student in a batch", () => open((c) => <StudentModal close={c} />)],
    ["download", "Import students", "Paste a list from Excel", () => open((c) => <ImportModal close={c} />)],
    ["layers", "Create batch", "New online or offline batch", () => open((c) => <BatchModal close={c} />)],
    ["badge", "Assign mentor", "Give a batch its mentor", () => open((c) => <MentorModal close={c} />, "sm")],
    ["users", "Add faculty", "New teacher login", () => open((c) => <StaffModal close={c} presetRole="faculty" />)],
    ["tasks", "Assign teacher", "Who teaches what, where", () => open((c) => <TeacherModal close={c} />, "sm")],
    ["spark", "Add mentor", "New mentor login", () => open((c) => <StaffModal close={c} presetRole="mentor" />)],
    ["shield", "Add department head", "Sees everything in one department", () => open((c) => <StaffModal close={c} presetRole="dept_head" />)],
    ["key", "Add academic head", "Sees everything, manages people", () => open((c) => <StaffModal close={c} presetRole="academic_head" />)],
    ["gauge", "Add operations", "Sees every department, sends suggestions", () => open((c) => <StaffModal close={c} presetRole="operations" />)],
    ["inbox", "Add sales head", "Follows up leads from Refer & Earn", () => open((c) => <StaffModal close={c} presetRole="sales_head" />)],
    ["dashboard", "Add department", "New department", () => open((c) => <DeptModal close={c} />, "sm")],
  ];
  return (
    <div className="qa-grid">
      {QUICK.map((q) => (
        <button className="qa" key={q[1]} onClick={q[3]}>
          <span className="qa-i">
            <Icon n={q[0]} />
          </span>
          <span>
            <b>{q[1]}</b>
            <small>{q[2]}</small>
          </span>
        </button>
      ))}
    </div>
  );
}
