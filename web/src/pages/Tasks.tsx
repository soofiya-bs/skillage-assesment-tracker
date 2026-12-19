import { useRef, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { Badge, BusyButton, EmptyState, Loaded, ScrollBox, StudentLink, useBusy } from "../components/ui";
import { api, del, formData, post, put } from "../lib/api";
import { cls, fmtDate, fmtDT, num } from "../lib/format";
import { taskModules } from "../lib/types";
import { BatchOptions } from "./manageModals";
import { ModuleEvaluationsPanel } from "./ModuleRatings";

export function Tasks() {
  const { user } = useSession();
  return user.role === "student" ? <StudentTasks /> : <StaffTasks />;
}

function TaskRow({ t }: { t: any }) {
  const { user } = useSession();
  const isA = t.kind === "assignment";
  const canEval = user.role !== "operations" && (user.role !== "faculty" || t.created_by === user.id); // faculty grade only the tasks they gave
  const needs = canEval ? (isA ? t.submitted - t.evaluated : t.evaluated ? 0 : 1) : 0;
  return (
    <tr>
      <td>
        <Link to={`/task/${t.id}`}>{t.title}</Link>
        {!!t.group_wise && <span className="badge b-good" style={{ marginLeft: 6 }}>Group</span>}
      </td>
      <td>
        <Badge s={t.kind} />
      </td>
      <td>
        {t.batch_name}
        <div className="small">
          <span className="muted">Module:</span> {t.category || "–"}
        </div>
      </td>
      <td>{t.created_by_name}</td>
      <td>{fmtDate(t.assigned_on)}</td>
      <td>{t.due_date ? fmtDT(t.due_date) : "–"}</td>
      <td className="num">{isA ? `${t.submitted}/${t.roster}` : "in class"}</td>
      <td className="num">
        {t.evaluated}/{isA ? t.submitted : t.roster}
        {!!t.evaluated_by_names?.length && <div className="small muted">by {t.evaluated_by_names.join(", ")}</div>}
      </td>
      <td>
        {needs > 0 && (
          <Link className="btn primary" to={`/task/${t.id}`}>
            Evaluate{isA ? ` (${needs})` : ""}
          </Link>
        )}
      </td>
    </tr>
  );
}

function StaffTasks() {
  const { user, meta } = useSession();
  const { open } = useModal();
  const [qs, setQs] = useSearchParams();
  const params = new URLSearchParams();
  ["batch_id", "kind", "mine", "module"].forEach((k) => qs.get(k) && params.set(k, qs.get(k)!));
  const key = params.toString();
  const q = useInfiniteQuery({
    queryKey: ["tasks", key],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => {
      const p = new URLSearchParams(params);
      if (pageParam) p.set("offset", String(pageParam));
      p.set("limit", "101"); // one extra tells us whether there are more
      return api<any[]>("/api/tasks?" + p);
    },
    getNextPageParam: (last, all) => (last.length > 100 ? all.length * 100 : undefined),
  });
  const [busy, run] = useBusy();
  const apply = (k: string, v: string) => {
    const n = new URLSearchParams(params);
    if (v) n.set(k, v);
    else n.delete(k);
    setQs(n);
  };
  const fac = user.role === "faculty";
  const modules = qs.get("category") === "modules";
  // the modules this person sees tasks for: in the chosen batch, or across their batches
  const moduleChoices = [
    ...new Set(
      (qs.get("batch_id") ? taskModules(meta, qs.get("batch_id")) : meta.batches.flatMap((b) => taskModules(meta, b.id))).map((m) => m.subject),
    ),
  ];
  const todo = useQuery({ queryKey: ["module-ratings-todo"], queryFn: () => api<any[]>("/api/module-ratings/todo"), enabled: user.role !== "operations" });
  const modsWaiting = (todo.data || []).filter((t) => t.status !== "complete").length;
  const keepBatch: Record<string, string> = qs.get("batch_id") ? { batch_id: qs.get("batch_id")! } : {};
  const list = q.data ? q.data.pages.flatMap((p) => p.slice(0, 100)) : [];
  const pages = q.data?.pages.length || 0;
  return (
    <>
      <div className="head">
        <div>
          <h1>Tasks & evaluation</h1>
          <div className="muted">
            {fac
              ? "The tasks of the modules you teach, by any teacher. You grade the ones you gave. "
              : user.role === "mentor"
                ? "Every module's tasks in the batches you mentor; in other batches, the modules you teach. "
                : user.role === "operations"
                  ? "Every task in every department (view only). "
                  : ""}
            Assignments are submitted by students; class activities are scored in class. Either can be evaluated per student or per group.
          </div>
        </div>
        {user.role !== "operations" && !modules && (
          <button className="primary" onClick={() => open((close) => <NewTaskModal close={close} />)}>
            <Icon n="plus" />
            New task / activity
          </button>
        )}
      </div>
      <div className="seg mb" role="tablist" aria-label="Category">
        <button role="tab" aria-selected={!modules} className={cls(!modules && "on")} onClick={() => setQs(keepBatch)}>
          <Icon n="tasks" />
          Activity hour
        </button>
        <button role="tab" aria-selected={modules} className={cls(modules && "on")} onClick={() => setQs({ category: "modules", ...keepBatch })}>
          <Icon n="cap" />
          Modules
          {modsWaiting > 0 && <b className="nav-badge">{modsWaiting}</b>}
        </button>
      </div>
      {modules && <ModuleEvaluationsPanel />}
      <div className="card mb" hidden={modules}>
        <div className="filters">
          <select
            value={qs.get("batch_id") || ""}
            onChange={(e) => {
              const n = new URLSearchParams(params);
              if (e.target.value) n.set("batch_id", e.target.value);
              else n.delete("batch_id");
              n.delete("module");
              setQs(n);
            }}
          >
            <BatchOptions meta={meta} all />
          </select>
          <select value={qs.get("module") || ""} onChange={(e) => apply("module", e.target.value)} aria-label="Module">
            <option value="">All modules</option>
            {moduleChoices.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
          <select value={qs.get("kind") || ""} onChange={(e) => apply("kind", e.target.value)}>
            <option value="">All types</option>
            <option value="assignment">Assignments</option>
            <option value="class_activity">Class activities</option>
            <option value="group">Group evaluations</option>
          </select>
          <label className="check">
            <input type="checkbox" checked={!!qs.get("mine")} onChange={(e) => apply("mine", e.target.checked ? "1" : "")} /> Only mine
          </label>
          <span className="spacer" />
          <span className="small muted">
            {pages > 1 ? `${list.length} tasks` : `${list.length}${q.hasNextPage ? "+" : ""} ${list.length === 1 ? "task" : "tasks"}`}
          </span>
        </div>
      </div>
      {!modules && <Loaded q={q}>
        {() => (
          <div className="card">
            <ScrollBox
              n={list.length}
              what="tasks"
              footer={
                q.hasNextPage && (
                  <div className="lb-toggle">
                    <BusyButton busy={busy || q.isFetchingNextPage} className="sm" onClick={() => run(() => q.fetchNextPage())}>
                      <Icon n="down" />
                      <span>Load 100 more</span>
                    </BusyButton>
                  </div>
                )
              }
            >
              <table>
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Type</th>
                    <th>Batch · module</th>
                    <th>Given by</th>
                    <th>Date</th>
                    <th>Due</th>
                    <th className="num">Submitted</th>
                    <th className="num">Evaluated</th>
                    <th></th>
                  </tr>
                </thead>
                <tbody>
                  {list.length ? (
                    list.map((t) => <TaskRow key={t.id} t={t} />)
                  ) : (
                    <tr>
                      <td colSpan={9}>
                        <EmptyState msg="No tasks match these filters." ic="tasks" />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </ScrollBox>
          </div>
        )}
      </Loaded>}
    </>
  );
}

// ------------------------------------------------------------------ evaluation criteria
type Crit = { name: string; max: number | string };
const PRESENTATION: Crit[] = [
  { name: "Research & Topic Understanding", max: 5 },
  { name: "Content Structure & Clarity", max: 5 },
  { name: "Confidence & Communication", max: 5 },
  { name: "Voice & Body Language", max: 5 },
  { name: "Audience Interaction & Time Management", max: 5 },
];
const critTotal = (c: Crit[]) => c.reduce((a, x) => a + (Number(x.max) || 0), 0);
const cleanCrit = (c: Crit[]) => c.filter((x) => String(x.name).trim()).map((x) => ({ name: String(x.name).trim(), max: Number(x.max) }));

/** Rows of criterion name + maximum mark. Each criterion becomes its own column when grading. */
function CriteriaEditor({ value, onChange }: { value: Crit[]; onChange: (c: Crit[]) => void }) {
  const set = (i: number, k: keyof Crit, v: string) => onChange(value.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  return (
    <div className="crit-edit">
      {value.map((x, i) => (
        <div className="crit-row" key={i}>
          <input value={x.name} placeholder={`Criterion ${i + 1}, e.g. Research`} aria-label={`Criterion ${i + 1} name`} onChange={(e) => set(i, "name", e.target.value)} />
          <input type="number" min="1" step="0.5" value={x.max} aria-label={`Criterion ${i + 1} maximum`} onChange={(e) => set(i, "max", e.target.value)} />
          <button type="button" className="sm ghost" aria-label={`Remove criterion ${i + 1}`} onClick={() => onChange(value.filter((_, j) => j !== i))}>
            <Icon n="x" />
          </button>
        </div>
      ))}
      <div className="row" style={{ gap: 8 }}>
        <button type="button" className="sm" onClick={() => onChange([...value, { name: "", max: 5 }])}>
          <Icon n="plus" />
          Add criterion
        </button>
        {!value.length && (
          <button type="button" className="sm ghost" onClick={() => onChange(PRESENTATION)}>
            Use presentation criteria (5 × 5)
          </button>
        )}
        <span className="spacer" />
        {!!value.length && <span className="small muted">Total: {num(critTotal(value))}</span>}
      </div>
    </div>
  );
}

function CriteriaModal({ t, close }: { t: any; close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [crit, setCrit] = useState<Crit[]>(t.criteria || []);
  return (
    <>
      <h2>Evaluation criteria</h2>
      <p className="muted">
        Each criterion gets its own column when you grade, and the total is worked out for you.
        {t.roster?.some((r: any) => r.score !== null) ? ` Students are already graded out of ${num(t.max_score)}, so the criteria must add up to ${num(t.max_score)}.` : ""}
      </p>
      <CriteriaEditor value={crit} onChange={setCrit} />
      <div className="modal-actions">
        <button type="button" onClick={close}>
          Cancel
        </button>
        <BusyButton
          busy={busy}
          className="primary"
          onClick={() =>
            run(async () => {
              try {
                await put("/api/tasks/" + t.id, { criteria: cleanCrit(crit) });
                close();
                toast("Criteria saved");
                changed();
              } catch (err: any) {
                toast(err.message, "error");
              }
            })
          }
        >
          <Icon n="check" />
          Save criteria
        </BusyButton>
      </div>
    </>
  );
}

/** Edit an activity: its title, its module and (the mentor / a head) who gave it. */
function EditTaskModal({ t, close }: { t: any; close: () => void }) {
  const { meta } = useSession();
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [title, setTitle] = useState<string>(t.title);
  const [module, setModule] = useState<string>(t.category || "General");
  const [giver, setGiver] = useState<string>(String(t.created_by));
  const mods = taskModules(meta, t.batch_id);
  const everyModule = (meta.module_scope || {})[String(t.batch_id)] === "all";
  const known = mods.some((m) => m.subject === module) || (everyModule && module === "General");
  // who can have given it: the batch's mentor or any of its teachers (from the server, with their modules)
  const givers: any[] = t.givers || [];
  // who entered the marks: one person for all of them (when several did, nothing changes unless one is chosen)
  const evaluators: number[] = [...new Set<number>((t.roster || []).filter((r: any) => r.score !== null && r.score !== undefined && r.evaluated_by).map((r: any) => r.evaluated_by))];
  const [evaluator, setEvaluator] = useState<string>(evaluators.length === 1 ? String(evaluators[0]) : "");
  const evalChoices = [
    ...givers,
    ...evaluators.filter((id) => !givers.some((g) => g.id === id)).map((id) => ({ id, name: t.roster.find((r: any) => r.evaluated_by === id)?.evaluated_by_name || "", modules: [] })),
  ];
  return (
    <>
      <h2>Edit activity</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          run(async () => {
            try {
              const body: any = { title, category: module };
              if (t.can_change_giver) body.created_by = +giver;
              if (t.can_change_giver && evaluator) body.evaluated_by = +evaluator;
              await put("/api/tasks/" + t.id, body);
              close();
              toast("Activity updated");
              changed();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label htmlFor="edit-title">Title</label>
          <input id="edit-title" required value={title} onChange={(e) => setTitle(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="edit-module">Module</label>
          <select id="edit-module" required value={module} onChange={(e) => setModule(e.target.value)}>
            {!known && <option value={module}>{module} (current)</option>}
            {mods.map((m) => (
              <option key={m.subject} value={m.subject}>
                Module {m.n}: {m.subject}
                {m.faculty.length ? " · " + m.faculty.map((f) => f.name).join(", ") : ""}
              </option>
            ))}
            {everyModule && <option value="General">General (not a module)</option>}
          </select>
        </div>
        {t.can_change_giver && (
          <div className="field">
            <label htmlFor="edit-giver">Given by</label>
            <select id="edit-giver" value={giver} onChange={(e) => setGiver(e.target.value)}>
              {givers.map((g: any) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                  {g.mentor ? " (mentor)" : ""}
                  {g.modules?.length ? " · " + g.modules.join(", ") : ""}
                </option>
              ))}
            </select>
            <div className="small muted">The batch's mentor or any of its teachers.</div>
          </div>
        )}
        {t.can_change_giver && evaluators.length > 0 && (
          <div className="field">
            <label htmlFor="edit-evaluator">Evaluated by</label>
            <select id="edit-evaluator" value={evaluator} onChange={(e) => setEvaluator(e.target.value)}>
              {evaluators.length > 1 && <option value="">Leave as is ({t.evaluated_by_names.join(", ")})</option>}
              {evalChoices.map((g: any) => (
                <option key={g.id} value={g.id}>
                  {g.name}
                  {g.mentor ? " (mentor)" : ""}
                  {g.modules?.length ? " · " + g.modules.join(", ") : ""}
                </option>
              ))}
            </select>
            <div className="small muted">Every mark of this activity is recorded as entered by them.</div>
          </div>
        )}
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="check" />
            Save
          </BusyButton>
        </div>
      </form>
    </>
  );
}

function NewTaskModal({ close }: { close: () => void }) {
  const { meta } = useSession();
  const toast = useToast();
  const nav = useNavigate();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [kind, setKind] = useState("assignment");
  const [crit, setCrit] = useState<Crit[]>([]);
  // faculty start on a batch where they teach a module
  const [batch, setBatch] = useState(String((meta.batches.find((b) => taskModules(meta, b.id).length) || meta.batches[0])?.id ?? ""));
  const [module, setModule] = useState("");
  const [groupWise, setGroupWise] = useState(false);
  const gq = useQuery({ queryKey: ["groups", Number(batch)], queryFn: () => api<any>(`/api/batches/${batch}/groups`), enabled: groupWise && !!batch });
  const mods = taskModules(meta, batch);
  const everyModule = (meta.module_scope || {})[batch] === "all";
  return (
    <>
      <h2>New task / activity</h2>
      {!meta.batches.length && <div className="warnbox mb">There are no batches yet. An admin or academic head creates them first.</div>}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
          if (!module) return toast("Choose the module this task is for.", "error");
          v.category = module;
          v.group_wise = groupWise;
          if (groupWise && gq.data && !gq.data.groups.length) return toast("This batch has no groups yet. The batch mentor creates them first.", "error");
          const c = cleanCrit(crit);
          if (c.length) {
            if (c.some((x) => !(x.max > 0))) return toast("Give every criterion a maximum mark.", "error");
            v.criteria = c;
          }
          run(async () => {
            try {
              const r = await post("/api/tasks", v);
              close();
              toast("Task created");
              changed();
              nav("/task/" + r.id);
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="field">
          <label>Type</label>
          <div className="seg">
            <button type="button" className={cls(kind === "assignment" && "on")} onClick={() => setKind("assignment")}>
              Assignment (students submit)
            </button>
            <button type="button" className={cls(kind === "class_activity" && "on")} onClick={() => setKind("class_activity")}>
              Class activity (evaluated in class)
            </button>
          </div>
        </div>
        <input type="hidden" name="kind" value={kind} />
        <div className="field">
          <label>Evaluation</label>
          <div className="seg">
            <button type="button" className={cls(!groupWise && "on")} onClick={() => setGroupWise(false)}>
              Individual (a mark for each student)
            </button>
            <button type="button" className={cls(groupWise && "on")} onClick={() => setGroupWise(true)}>
              <Icon n="users" />
              Group (one mark per group)
            </button>
          </div>
          {groupWise && gq.data && (
            gq.data.groups.length ? (
              <div className="small muted" style={{ marginTop: 6 }}>
                Every member gets their group's mark. {gq.data.groups.length} groups: {gq.data.groups.map((g: any) => g.name).join(", ")}
                {gq.data.ungrouped?.length ? ` · ${gq.data.ungrouped.length} students not in a group are graded on their own` : ""}
              </div>
            ) : (
              <div className="warnbox" style={{ marginTop: 6 }}>
                This batch has no groups yet. The batch mentor creates them under My batches → Groups.
              </div>
            )
          )}
        </div>
        <div className="field">
          <label>Title</label>
          <input name="title" required placeholder="e.g. React hooks practice set" />
        </div>
        <div className="form-grid">
          <div className="field">
            <label>Batch</label>
            <select
              name="batch_id"
              required
              value={batch}
              onChange={(e) => {
                setBatch(e.target.value);
                setModule("");
              }}
            >
              <BatchOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label htmlFor="task-module">Module</label>
            <select id="task-module" required value={module} onChange={(e) => setModule(e.target.value)}>
              <option value="">{mods.length || everyModule ? "Choose the module" : "You don't teach a module in this batch"}</option>
              {mods.map((m) => (
                <option key={m.subject} value={m.subject}>
                  Module {m.n}: {m.subject}
                  {m.faculty.length ? " · " + m.faculty.map((f) => f.name).join(", ") : ""}
                </option>
              ))}
              {everyModule && <option value="General">General (not a module)</option>}
            </select>
            {!mods.length && !everyModule && <div className="small muted">Tasks are given for the modules you teach. Ask the academic head to assign you one.</div>}
          </div>
          <div className="field">
            <label>Max score</label>
            {cleanCrit(crit).length ? (
              <input type="number" value={critTotal(cleanCrit(crit))} disabled title="The total of the criteria below" />
            ) : (
              <input name="max_score" type="number" min="1" defaultValue="10" />
            )}
          </div>
          <div className="field">
            <label>Weight</label>
            <input name="weight" type="number" min="0.5" step="0.5" defaultValue="1" />
          </div>
          <div className="field" style={{ display: kind === "assignment" ? "" : "none" }}>
            <label>Due date & time</label>
            <input name="due_date" type="datetime-local" />
          </div>
        </div>
        <div className="field">
          <label>Instructions</label>
          <textarea name="description" />
        </div>
        <div className="field">
          <label>
            Evaluation criteria <span className="muted">(optional: each one is a separate column when grading)</span>
          </label>
          <CriteriaEditor value={crit} onChange={setCrit} />
        </div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="check" />
            Create
          </BusyButton>
        </div>
      </form>
    </>
  );
}

export function TaskPage() {
  const { id } = useParams();
  const { user } = useSession();
  const q = useQuery({ queryKey: ["task", id], queryFn: () => api("/api/tasks/" + id) });
  return <Loaded q={q}>{(t: any) => (user.role === "student" ? <StudentTask t={t} /> : <EvaluateTask t={t} stamp={q.dataUpdatedAt} />)}</Loaded>;
}

function EvaluateTask({ t, stamp }: { t: any; stamp: number }) {
  const { user, isHead } = useSession();
  const toast = useToast();
  const { confirm } = useModal();
  const nav = useNavigate();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const body = useRef<HTMLTableSectionElement>(null);
  const isA = t.kind === "assignment";
  const canEval = t.can_evaluate !== false;
  const { open } = useModal();
  const crit: { name: string; max: number }[] = t.criteria || [];
  const hasCrit = crit.length > 0;
  const retotal = (tr: HTMLTableRowElement) => {
    const vals = [...tr.querySelectorAll<HTMLInputElement>(".crit")].map((i) => i.value);
    const out = tr.querySelector(".tot");
    if (out) out.textContent = vals.every((v) => v === "") ? "–" : num(vals.reduce((a, v) => a + (Number(v) || 0), 0));
  };
  const done = t.roster.filter((r: any) => r.score !== null).length;
  // temporary: the batch mentor (or a head) marks work handed in before the app as submitted, so it can be graded
  const MARKED = "(Marked as submitted by the mentor)";
  const canMark = isA && !!t.can_mark_submitted;
  const notIn = t.roster.filter((r: any) => !r.submitted_at).map((r: any) => r.student_id);
  const markSubmitted = (ids: number[], submitted: boolean) =>
    run(async () => {
      try {
        const r = await post(`/api/tasks/${t.id}/mark-submitted`, { student_ids: ids, submitted });
        toast(submitted ? `Marked ${r.changed} as submitted. You can now enter their marks.` : "No longer marked as submitted");
        await changed();
      } catch (e: any) {
        toast(e.message, "error");
      }
    });
  const gw = !!t.group_wise;
  // the rows to grade: each group once (showing a member's submission and marks), then students with no group
  const units: { key: string; group?: any; r: any }[] = gw
    ? [
        ...(t.groups || [])
          .filter((g: any) => g.members.length)
          .map((g: any) => {
            const mine = t.roster.filter((r: any) => r.group_id === g.id);
            const rep = mine.find((r: any) => r.submitted_at) || mine.find((r: any) => r.score !== null) || mine[0] || {};
            return { key: "g" + g.id, group: g, r: { ...rep, name: g.name } };
          }),
        ...t.roster.filter((r: any) => !r.group_id).map((r: any) => ({ key: "s" + r.student_id, r })),
      ]
    : t.roster.map((r: any) => ({ key: "s" + r.student_id, r }));
  const ROWS = "tr[data-s],tr[data-g]";
  const who = (tr: HTMLTableRowElement) => (tr.dataset.g ? { group_id: +tr.dataset.g } : { student_id: +tr.dataset.s! });
  const save = () =>
    run(async () => {
      const trs = [...body.current!.querySelectorAll<HTMLTableRowElement>(ROWS)];
      let grades: any[];
      if (hasCrit) {
        const rowsIn = trs.map((tr) => ({
          name: tr.dataset.n!,
          ...who(tr),
          criteria: [...tr.querySelectorAll<HTMLInputElement>(".crit")].map((i) => i.value),
          feedback: tr.querySelector<HTMLInputElement>(".fb")!.value,
        }));
        const partial = rowsIn.find((g) => g.criteria.some((v) => v === "") && g.criteria.some((v) => v !== ""));
        if (partial) return toast(`Fill in every criterion for ${partial.name}, or leave them all blank.`, "error");
        grades = rowsIn.filter((g) => g.criteria.every((v) => v !== ""));
        const bad = grades.find((g) => g.criteria.some((v: string, k: number) => +v < 0 || +v > crit[k].max));
        if (bad) return toast(`Check ${bad.name}'s marks: each criterion has its own maximum.`, "error");
      } else {
        grades = trs
          .map((tr) => ({
            ...who(tr),
            score: tr.querySelector<HTMLInputElement>(".score")!.value,
            feedback: tr.querySelector<HTMLInputElement>(".fb")!.value,
          }))
          .filter((g) => g.score !== "");
        const bad = grades.find((g) => +g.score < 0 || +g.score > t.max_score);
        if (bad) return toast(`Scores must be between 0 and ${num(t.max_score)}.`, "error");
      }
      if (!grades.length) return toast("Enter at least one score first.", "error");
      try {
        const r = await post(`/api/tasks/${t.id}/evaluate`, { grades });
        toast(`Saved ${r.evaluated} evaluations. Rankings and reports are updated.`);
        await changed();
      } catch (e: any) {
        toast(e.message, "error");
      }
    });
  return (
    <>
      <div className="head">
        <div>
          <Link className="back" to="/tasks">
            <Icon n="left" />
            Tasks
          </Link>
          <h1>{t.title}</h1>
          <div className="muted">
            <Badge s={t.kind} /> {gw && <span className="badge b-good">Group evaluation</span>} {t.batch_name} · max {num(t.max_score)} · weight {num(t.weight)}
            {t.due_date ? " · due " + fmtDT(t.due_date) : ""}
          </div>
          <div className="task-who">
            <span>
              <span className="muted">Module</span> <b>{t.category || "General"}</b>
            </span>
            <span>
              <span className="muted">Given by</span> <b>{t.created_by_name}</b>
            </span>
            <span>
              <span className="muted">Evaluated by</span> <b>{t.evaluated_by_names?.length ? t.evaluated_by_names.join(", ") : "not yet"}</b>
            </span>
            {t.can_edit && (
              <button className="btn sm" onClick={() => open((c) => <EditTaskModal t={t} close={c} />)}>
                Edit
              </button>
            )}
          </div>
        </div>
        <div className="row">
          {canEval && done === 0 && (
            <BusyButton
              busy={busy}
              onClick={() =>
                run(async () => {
                  try {
                    await put("/api/tasks/" + t.id, { group_wise: !gw });
                    toast(gw ? "Now evaluated per student" : "Now evaluated per group");
                    await changed();
                  } catch (err: any) {
                    toast(err.message, "error");
                  }
                })
              }
            >
              <Icon n="users" />
              {gw ? "Evaluate individually" : "Evaluate by group"}
            </BusyButton>
          )}
          {canEval && (
            <button onClick={() => open((c) => <CriteriaModal t={t} close={c} />)}>
              <Icon n="layers" />
              {hasCrit ? "Edit criteria" : "Add criteria"}
            </button>
          )}
          {(t.created_by === user.id || isHead) && (
            <button
              className="danger"
              onClick={() =>
                confirm("Delete this task?", "All submissions and scores for it will be removed. This cannot be undone.", "Delete task", async () => {
                  await del("/api/tasks/" + t.id);
                  toast("Task deleted");
                  nav("/tasks");
                  changed();
                })
              }
            >
              <Icon n="trash" />
              Delete
            </button>
          )}
        </div>
      </div>
      {t.description && <div className="card mb">{t.description}</div>}
      <div className="card">
        <div className="card-h">
          <h2>
            <Icon n={isA ? "inbox" : "tasks"} />
            {isA ? "Submissions" : "Record in-class scores"}
          </h2>
          <span className={"badge " + (done === t.roster.length ? "b-evaluated" : "b-pending")}>
            {done}/{t.roster.length} evaluated
          </span>
          <span className="spacer" />
          {!isA && canEval && (
            <button
              onClick={() => {
                if (hasCrit)
                  body.current!.querySelectorAll<HTMLTableRowElement>(ROWS).forEach((tr) => {
                    tr.querySelectorAll<HTMLInputElement>(".crit").forEach((i, k) => {
                      if (i.value === "") i.value = String(crit[k].max);
                    });
                    retotal(tr);
                  });
                else
                  body.current!.querySelectorAll<HTMLInputElement>(".score").forEach((i) => {
                    if (i.value === "") i.value = String(t.max_score);
                  });
              }}
            >
              Fill blanks with full marks
            </button>
          )}
          {canMark && notIn.length > 0 && (
            <BusyButton busy={busy} onClick={() => markSubmitted(notIn, true)}>
              <Icon n="check" />
              Mark all not submitted as submitted ({notIn.length})
            </BusyButton>
          )}
          {canEval && (
            <BusyButton busy={busy} className="primary" onClick={save}>
              <Icon n="check" />
              Save evaluations
            </BusyButton>
          )}
        </div>
        {!canEval && <div className="infobox mb">View only: {t.created_by_name}, the batch mentor or a head grades this activity.</div>}
        {gw && (
          <div className="infobox mb">
            Group-wise: each group is graded once and every member gets the group's mark.
            {(t.groups || []).length ? "" : " This batch has no groups yet; students are listed one by one."}{" "}
            <Link to={`/batch/${t.batch_id}/groups`}>See the groups</Link>
          </div>
        )}
        {canMark && notIn.length > 0 && (
          <div className="infobox mb">
            Work handed in before the app? Mark it as submitted (one by one, or all at once), then enter the marks. Save any marks you have typed first.
          </div>
        )}
        {canEval && !isA && !gw && <div className="infobox mb">Leave a student blank if absent; once any score is saved, blanks count as 0 (absent).</div>}
        {canEval && !isA && gw && <div className="infobox mb">Leave a group blank if it didn't take part; once any score is saved, blanks count as 0 (absent).</div>}
        {hasCrit && <div className="small muted mb">Marks per criterion; the total out of {num(t.max_score)} is worked out for you.</div>}
        {/* its own scroll area, so the column headings and student names stay in view while grading */}
        <div className="tablewrap grade-wrap">
          <table>
            <thead>
              <tr>
                <th>{gw ? "Group / student" : "Student"}</th>
                {isA && (
                  <>
                    <th>Submission</th>
                    <th>Submitted</th>
                  </>
                )}
                {hasCrit ? (
                  <>
                    {crit.map((c) => (
                      <th key={c.name} className="crit-h" title={c.name}>
                        {c.name} <span className="muted">/{num(c.max)}</span>
                      </th>
                    ))}
                    <th className="num">Total / {num(t.max_score)}</th>
                  </>
                ) : (
                  <th>Score / {num(t.max_score)}</th>
                )}
                <th>Feedback</th>
              </tr>
            </thead>
            <tbody ref={body} key={stamp}>
              {units.map(({ key, group, r }) => {
                const can = canEval && (!isA || r.submitted_at);
                const late = isA && r.submitted_at && t.due_date && r.submitted_at > t.due_date;
                return (
                  <tr
                    key={key}
                    data-s={group ? undefined : r.student_id}
                    data-g={group ? group.id : undefined}
                    data-n={r.name}
                    className={group ? "group-row" : undefined}
                    onInput={hasCrit ? (e) => retotal(e.currentTarget) : undefined}
                  >
                    {group ? (
                      <td>
                        <b>{group.name}</b>
                        <div className="small muted">
                          {group.members.map((m: any) => (m.id === group.leader_id ? m.name + " (leader)" : m.name)).join(", ")}
                        </div>
                      </td>
                    ) : (
                      <td>
                        <StudentLink id={r.student_id}>{r.name}</StudentLink>
                        <div className="small muted">
                          {r.roll_no}
                          {gw ? " · not in a group" : ""}
                        </div>
                      </td>
                    )}
                    {isA && (
                      <>
                        <td>
                          {r.submitted_at ? (
                            <>
                              {r.link && (
                                <>
                                  <a href={r.link} target="_blank" rel="noopener">
                                    Open link
                                  </a>{" "}
                                </>
                              )}
                              <span className="small">{(r.content || "").slice(0, 80)}</span>
                              {canMark && r.content === MARKED && (r.score === null || r.score === undefined) && (
                                <>
                                  {" "}
                                  <button type="button" className="btn sm" disabled={busy} onClick={() => markSubmitted([r.student_id], false)}>
                                    Undo
                                  </button>
                                </>
                              )}
                            </>
                          ) : (
                            <>
                              <span className="muted">Not submitted</span>
                              {canMark && (
                                <>
                                  {" "}
                                  <button type="button" className="btn sm" disabled={busy} onClick={() => markSubmitted([r.student_id], true)}>
                                    Mark as submitted
                                  </button>
                                </>
                              )}
                            </>
                          )}
                        </td>
                        <td>
                          {r.submitted_at ? (
                            <>
                              {fmtDT(r.submitted_at)}
                              {late && (
                                <>
                                  {" "}
                                  <span className="badge b-missed">late</span>
                                </>
                              )}
                            </>
                          ) : (
                            "–"
                          )}
                        </td>
                      </>
                    )}
                    {hasCrit ? (
                      <>
                        {crit.map((c, k) => (
                          <td key={c.name}>
                            <input
                              className="crit"
                              type="number"
                              step="0.5"
                              min="0"
                              max={c.max}
                              aria-label={`${r.name}: ${c.name}`}
                              title={`${c.name} (out of ${num(c.max)})`}
                              placeholder={`/${num(c.max)}`}
                              defaultValue={r.criteria_scores?.[k] ?? ""}
                              disabled={!can}
                            />
                          </td>
                        ))}
                        <td className="num">
                          <b className="tot">{r.score !== null && r.score !== undefined ? num(r.score) : "–"}</b>
                        </td>
                      </>
                    ) : (
                      <td>
                        <input className="score" type="number" step="0.5" min="0" max={t.max_score} defaultValue={r.score ?? ""} disabled={!can} />
                      </td>
                    )}
                    <td>
                      <input className="fb" defaultValue={r.feedback || ""} disabled={!can} placeholder="optional" />
                      {r.evaluated_by_name && r.score !== null && r.score !== undefined && <div className="small muted">by {r.evaluated_by_name}</div>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}

function StudentTasks() {
  const { user } = useSession();
  const q = useQuery({ queryKey: ["tasks", "mine"], queryFn: () => api<any[]>("/api/tasks") });
  const status = (t: any) =>
    t.kind === "class_activity"
      ? t.my_score !== null
        ? "evaluated"
        : t.evaluated
          ? "absent"
          : "not_yet_held"
      : t.my_score !== null
        ? "evaluated"
        : t.my_submitted_at
          ? "awaiting_evaluation"
          : t.due_date && t.due_date < new Date().toISOString().replace("T", " ")
            ? "missed"
            : "pending";
  return (
    <Loaded q={q}>
      {(list) => (
        <>
          <div className="head">
            <div>
              <h1>My tasks</h1>
              <div className="muted">
                {user.batch_name} · {list.length} tasks
              </div>
            </div>
          </div>
          <div className="card">
            <ScrollBox n={list.length} what="tasks">
              <table>
                <thead>
                  <tr>
                    <th>Title</th>
                    <th>Type</th>
                    <th>Given by</th>
                    <th>Due</th>
                    <th>Status</th>
                    <th className="num">Score</th>
                  </tr>
                </thead>
                <tbody>
                  {list.length ? (
                    list.map((t) => (
                      <tr key={t.id}>
                        <td>
                          <Link to={`/task/${t.id}`}>{t.title}</Link>
                          <div className="small muted">Module: {t.category || "General"}</div>
                        </td>
                        <td>
                          <Badge s={t.kind} />
                        </td>
                        <td>{t.created_by_name}</td>
                        <td>{t.due_date ? fmtDT(t.due_date) : "in class"}</td>
                        <td>
                          <Badge s={status(t)} />
                        </td>
                        <td className="num">
                          {t.my_score !== null ? `${num(t.my_score)}/${num(t.max_score)}` : "–"}
                          {t.my_score !== null && t.my_evaluated_by_name && <div className="small muted">by {t.my_evaluated_by_name}</div>}
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={6}>
                        <EmptyState msg="No tasks yet." ic="tasks" />
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </ScrollBox>
          </div>
        </>
      )}
    </Loaded>
  );
}

function StudentTask({ t }: { t: any }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const my = t.my || {};
  const closed = my.score !== null && my.score !== undefined;
  return (
    <>
      <div className="head">
        <div>
          <Link className="back" to="/tasks">
            <Icon n="left" />
            My tasks
          </Link>
          <h1>{t.title}</h1>
          <div className="muted">
            <Badge s={t.kind} /> {t.category || "General"} · by {t.created_by_name} · max {num(t.max_score)}
            {t.due_date ? " · due " + fmtDT(t.due_date) : ""}
          </div>
        </div>
      </div>
      {t.description && <div className="card mb">{t.description}</div>}
      {!!t.group_wise && (
        <div className="infobox mb">
          {t.my_group ? (
            <>
              Group activity for <b>{t.my_group.name}</b> (leader: {t.my_group.leader_name || "not chosen"}). Your group gets one mark together
              {t.kind === "assignment" ? ", and one submission counts for everyone in the group" : ""}.
            </>
          ) : (
            "This is a group activity. You aren't in a group yet, so you're graded on your own."
          )}
        </div>
      )}
      {closed && (
        <div className="card mb">
          <h2>
            Result: {num(my.score)} / {num(t.max_score)}
          </h2>
          {t.criteria?.length > 0 && my.criteria_scores && (
            <table className="mb" style={{ maxWidth: 520 }}>
              <tbody>
                {t.criteria.map((c: any, k: number) => (
                  <tr key={c.name}>
                    <td>{c.name}</td>
                    <td className="num">
                      <b>{num(my.criteria_scores[k])}</b> / {num(c.max)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
          {my.feedback && <div>“{my.feedback}”</div>}
        </div>
      )}
      {t.kind === "class_activity" ? (
        <div className="card">This activity is conducted and evaluated in class. Nothing to submit.</div>
      ) : closed ? null : (
        <div className="card">
          <h2>{my.submitted_at ? "Update your submission" : "Submit your work"}</h2>
          {my.submitted_at && <div className="small muted mb">Last submitted {fmtDT(my.submitted_at)}</div>}
          <form
            key={my.submitted_at || "new"}
            onSubmit={(e) => {
              e.preventDefault();
              const v = formData(e.currentTarget);
              if (!String(v.content).trim() && !String(v.link).trim()) return toast("Add an answer or a link before submitting.", "error");
              run(async () => {
                try {
                  const r = await post(`/api/tasks/${t.id}/submit`, v);
                  toast(r.late ? "Submitted (after the deadline)" : "Submitted on time");
                  await changed();
                } catch (err: any) {
                  toast(err.message, "error");
                }
              });
            }}
          >
            <div className="field">
              <label>Answer / notes</label>
              <textarea name="content" defaultValue={my.content || ""} />
            </div>
            <div className="field">
              <label>Link (GitHub, Drive, etc.)</label>
              <input name="link" type="url" defaultValue={my.link || ""} placeholder="https://" />
            </div>
            <BusyButton busy={busy} className="primary">
              <Icon n="check" />
              Submit
            </BusyButton>
          </form>
        </div>
      )}
    </>
  );
}
