import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, Navigate, useParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BusyButton, EmptyState, Loaded, useBusy } from "../components/ui";
import { api, del, post, put } from "../lib/api";

// A department's modules (its syllabus), in order, with the faculty who manage each one.
// The department head (and the admin / academic head) can change them; other staff read them.

function useAct() {
  const toast = useToast();
  const changed = useChanged();
  return async (fn: () => Promise<unknown>, msg: string) => {
    try {
      await fn();
      toast(msg);
    } catch (err: any) {
      toast(err.message, "error");
    }
    await changed(true); // also refreshes batch subjects, which follow the modules
  };
}

function ModuleRow({ m, n, total, d, manage, ids }: { m: any; n: number; total: number; d: number; manage: boolean; ids: number[] }) {
  const { meta } = useSession();
  const { confirm } = useModal();
  const act = useAct();
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(m.name);
  const fids: number[] = m.faculty.map((f: any) => f.id);
  const teachers = meta.staff.filter((s) => (s.role === "faculty" || s.role === "mentor") && !fids.includes(s.id));
  const move = (to: number) => {
    const next = [...ids];
    next.splice(n - 1, 1);
    next.splice(to - 1, 0, m.id);
    act(() => put(`/api/departments/${d}/modules/order`, { ids: next }), "Order saved");
  };
  return (
    <tr>
      <td className="mod-n">Module {n}</td>
      <td>
        {editing ? (
          <form
            className="row"
            style={{ gap: 6 }}
            onSubmit={(e) => {
              e.preventDefault();
              act(() => put(`/api/modules/${m.id}`, { name }), "Module renamed").then(() => setEditing(false));
            }}
          >
            <input value={name} maxLength={120} required autoFocus onChange={(e) => setName(e.target.value)} aria-label="Module name" />
            <button className="sm primary">Save</button>
            <button type="button" className="sm" onClick={() => (setName(m.name), setEditing(false))}>
              Cancel
            </button>
          </form>
        ) : (
          <b>{m.name}</b>
        )}
      </td>
      <td>
        <div className="tags" style={{ maxWidth: "none" }}>
          {m.faculty.map((f: any) => (
            <span className="chip-tag" key={f.id}>
              {f.name}
              {!f.active && <span className="small muted">&nbsp;(inactive)</span>}
              {manage && (
                <button
                  type="button"
                  aria-label={`Remove ${f.name} from ${m.name}`}
                  onClick={() => act(() => put(`/api/modules/${m.id}`, { faculty_ids: fids.filter((x) => x !== f.id) }), `${f.name} removed`)}
                >
                  <Icon n="x" />
                </button>
              )}
            </span>
          ))}
          {!m.faculty.length && !manage && <span className="muted">No faculty yet</span>}
          {manage && (
            <select
              value=""
              style={{ width: "auto" }}
              aria-label={`Assign faculty to ${m.name}`}
              onChange={(e) => {
                const id = Number(e.target.value);
                if (id) act(() => put(`/api/modules/${m.id}`, { faculty_ids: [...fids, id] }), "Faculty assigned");
              }}
            >
              <option value="">{m.faculty.length ? "+ Add faculty" : "Assign faculty"}</option>
              {teachers.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name}
                  {t.role === "mentor" ? " (mentor)" : ""}
                </option>
              ))}
            </select>
          )}
        </div>
      </td>
      {manage && (
        <td className="num">
          <div className="acts mod-acts">
            <button className="sm ghost" disabled={n === 1} aria-label={`Move ${m.name} up`} title="Move up" onClick={() => move(n - 1)}>
              <Icon n="up" />
            </button>
            <button className="sm ghost" disabled={n === total} aria-label={`Move ${m.name} down`} title="Move down" onClick={() => move(n + 1)}>
              <Icon n="down" />
            </button>
            <button className="sm" onClick={() => setEditing(true)}>
              Rename
            </button>
            <button
              className="sm ghost danger"
              onClick={() =>
                confirm(`Remove ${m.name}?`, "Its faculty assignments are removed too. Batches keep their own subjects.", "Remove module", () =>
                  act(() => del(`/api/modules/${m.id}`), "Module removed"),
                )
              }
            >
              <Icon n="trash" />
            </button>
          </div>
        </td>
      )}
    </tr>
  );
}

/** Department tabs at the top of the Modules page (for anyone who can see more than one department). */
function DeptTabs({ current }: { current: number }) {
  const { meta } = useSession();
  if (meta.departments.length < 2) return null;
  return (
    <div className="tabs">
      {meta.departments.map((dep) => (
        <Link key={dep.id} to={`/modules/${dep.id}`} className={dep.id === current ? "active" : ""}>
          {dep.name}
          {dep.subjects?.length ? <span className="small muted"> · {dep.subjects.length}</span> : null}
        </Link>
      ))}
    </div>
  );
}

/** /modules from the menu: a department head goes to their department, everyone else to the first one. */
export function ModulesIndex() {
  const { meta, user } = useSession();
  const to = user.role === "dept_head" && user.department_id ? user.department_id : meta.departments[0]?.id;
  if (!to)
    return (
      <div className="card">
        <EmptyState msg="There are no departments yet. Add one under Manage → Departments, then add its modules here." ic="layers" />
      </div>
    );
  return <Navigate to={`/modules/${to}`} replace />;
}

/** "My modules" in the menu: the modules this person manages, by department. */
export function MyModulesPage() {
  return (
    <>
      <div className="head">
        <div>
          <h1>My modules</h1>
          <div className="muted">The modules you manage, and who shares each one with you.</div>
        </div>
      </div>
      <MyModules full />
    </>
  );
}

export function ModulesPage() {
  const { id } = useParams();
  const d = Number(id);
  const act = useAct();
  const [busy, run] = useBusy();
  const [name, setName] = useState("");
  const q = useQuery({ queryKey: ["modules", d], queryFn: () => api<any>(`/api/departments/${d}/modules`) });
  return (
    <Loaded q={q}>
      {(r) => {
        const ids = r.modules.map((m: any) => m.id);
        return (
          <>
            <DeptTabs current={d} />
            <div className="head">
              <div>
                <h1>{r.department.name}: modules</h1>
                <div className="muted">
                  The department's syllabus and who manages each module. {r.heads.length ? `Head: ${r.heads.join(", ")}.` : "No department head yet."}
                  {r.can_manage ? " New batches in this department start with these modules." : ""}
                </div>
              </div>
            </div>
            <div className="card">
              {r.modules.length ? (
                <div className="tablewrap">
                  <table>
                    <thead>
                      <tr>
                        <th>#</th>
                        <th>Module</th>
                        <th>Faculty</th>
                        {r.can_manage && <th className="num">Actions</th>}
                      </tr>
                    </thead>
                    <tbody>
                      {r.modules.map((m: any, i: number) => (
                        <ModuleRow key={m.id} m={m} n={i + 1} total={r.modules.length} d={d} manage={r.can_manage} ids={ids} />
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState msg={r.can_manage ? "No modules yet. Add the first one below." : "No modules yet."} ic="layers" />
              )}
              {r.can_manage && (
                <form
                  className="row mod-add"
                  onSubmit={(e) => {
                    e.preventDefault();
                    run(() => act(() => post(`/api/departments/${d}/modules`, { name }), "Module added").then(() => setName("")));
                  }}
                >
                  <input value={name} required maxLength={120} placeholder={`Module ${r.modules.length + 1} name`} aria-label="New module name" onChange={(e) => setName(e.target.value)} />
                  <BusyButton busy={busy} className="primary">
                    <Icon n="plus" />
                    Add module
                  </BusyButton>
                </form>
              )}
            </div>
          </>
        );
      }}
    </Loaded>
  );
}

/** "Modules I manage" for a faculty member (dashboard / profile). */
export function MyModules({ full = false }: { full?: boolean }) {
  const { user } = useSession();
  const q = useQuery({ queryKey: ["my-modules"], queryFn: () => api<any[]>("/api/me/modules") });
  if (!q.data?.length)
    return full ? (
      <div className="card">
        <EmptyState msg={q.isLoading ? "Loading…" : "You don't manage any modules yet. Your department head assigns them."} ic="layers" />
      </div>
    ) : null;
  return (
    <div className="card mb">
      <div className="card-h">
        <h2>
          <Icon n="layers" />
          Modules I manage
        </h2>
      </div>
      {q.data.map((m) => (
        <div className="list-row" key={m.id}>
          <div className="grow">
            <b>
              Module {m.number}: {m.name}
            </b>
            <div className="small muted">
              {m.department_name}
              {m.faculty.length > 1 ? " · with " + m.faculty.filter((f: any) => f.id !== user.id).map((f: any) => f.name).join(", ") : ""}
            </div>
          </div>
          <Link to={`/modules/${m.department_id}`}>Syllabus →</Link>
        </div>
      ))}
    </div>
  );
}
