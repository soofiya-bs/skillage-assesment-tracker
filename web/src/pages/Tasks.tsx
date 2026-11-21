import { useRef, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { useChanged, useSession } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { Badge, BusyButton, EmptyState, Loaded, ScrollBox, StudentLink, useBusy } from "../components/ui";
import { api, del, formData, post } from "../lib/api";
import { cls, fmtDate, fmtDT, num } from "../lib/format";
import { BatchOptions } from "./manageModals";

export function Tasks() {
  const { user } = useSession();
  return user.role === "student" ? <StudentTasks /> : <StaffTasks />;
}

function TaskRow({ t }: { t: any }) {
  const { user } = useSession();
  const isA = t.kind === "assignment";
  const canEval = user.role !== "faculty" || t.created_by === user.id; // faculty grade only the tasks they gave
  const needs = canEval ? (isA ? t.submitted - t.evaluated : t.evaluated ? 0 : 1) : 0;
  return (
    <tr>
      <td>
        <Link to={`/task/${t.id}`}>{t.title}</Link>
      </td>
      <td>
        <Badge s={t.kind} />
      </td>
      <td>{t.batch_name}</td>
      <td>{t.created_by_name}</td>
      <td>{fmtDate(t.assigned_on)}</td>
      <td>{t.due_date ? fmtDT(t.due_date) : "–"}</td>
      <td className="num">{isA ? `${t.submitted}/${t.roster}` : "in class"}</td>
      <td className="num">
        {t.evaluated}/{isA ? t.submitted : t.roster}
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
  ["batch_id", "kind", "mine"].forEach((k) => qs.get(k) && params.set(k, qs.get(k)!));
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
  const list = q.data ? q.data.pages.flatMap((p) => p.slice(0, 100)) : [];
  const pages = q.data?.pages.length || 0;
  return (
    <>
      <div className="head">
        <div>
          <h1>Tasks & evaluation</h1>
          <div className="muted">
            {fac
              ? "Every task in the batches you teach, by any teacher. You grade the ones you gave. "
              : user.role === "mentor"
                ? "Every task given in your batches, by any teacher. "
                : ""}
            Assignments are submitted by students; class activities are scored in class.
          </div>
        </div>
        <button className="primary" onClick={() => open((close) => <NewTaskModal close={close} />)}>
          <Icon n="plus" />
          New task / activity
        </button>
      </div>
      <div className="card mb">
        <div className="filters">
          <select value={qs.get("batch_id") || ""} onChange={(e) => apply("batch_id", e.target.value)}>
            <BatchOptions meta={meta} all />
          </select>
          <select value={qs.get("kind") || ""} onChange={(e) => apply("kind", e.target.value)}>
            <option value="">All types</option>
            <option value="assignment">Assignments</option>
            <option value="class_activity">Class activities</option>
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
      <Loaded q={q}>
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
                    <th>Batch</th>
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
      </Loaded>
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
  const [batch, setBatch] = useState(String(meta.batches[0]?.id ?? ""));
  const subjects = [...new Set(meta.faculty_batches.filter((x) => String(x.batch_id) === batch).map((x) => x.subject))];
  return (
    <>
      <h2>New task / activity</h2>
      {!meta.batches.length && <div className="warnbox mb">There are no batches yet. An admin or academic head creates them first.</div>}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          const v = formData(e.currentTarget);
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
          <label>Title</label>
          <input name="title" required placeholder="e.g. React hooks practice set" />
        </div>
        <div className="form-grid">
          <div className="field">
            <label>Batch</label>
            <select name="batch_id" required value={batch} onChange={(e) => setBatch(e.target.value)}>
              <BatchOptions meta={meta} />
            </select>
          </div>
          <div className="field">
            <label>Subject / category</label>
            <input name="category" list="subj" placeholder="e.g. React" />
            <datalist id="subj">
              {subjects.map((s) => (
                <option key={s} value={s} />
              ))}
            </datalist>
          </div>
          <div className="field">
            <label>Max score</label>
            <input name="max_score" type="number" min="1" defaultValue="10" />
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
  const done = t.roster.filter((r: any) => r.score !== null).length;
  const save = () =>
    run(async () => {
      const grades = [...body.current!.querySelectorAll<HTMLTableRowElement>("tr[data-s]")]
        .map((tr) => ({
          student_id: +tr.dataset.s!,
          score: tr.querySelector<HTMLInputElement>(".score")!.value,
          feedback: tr.querySelector<HTMLInputElement>(".fb")!.value,
        }))
        .filter((g) => g.score !== "");
      if (!grades.length) return toast("Enter at least one score first.", "error");
      const bad = grades.find((g) => +g.score < 0 || +g.score > t.max_score);
      if (bad) return toast(`Scores must be between 0 and ${num(t.max_score)}.`, "error");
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
            <Badge s={t.kind} /> {t.batch_name} · by {t.created_by_name} · max {num(t.max_score)} · weight {num(t.weight)}
            {t.due_date ? " · due " + fmtDT(t.due_date) : ""}
          </div>
        </div>
        <div className="row">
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
              onClick={() =>
                body.current!.querySelectorAll<HTMLInputElement>(".score").forEach((i) => {
                  if (i.value === "") i.value = String(t.max_score);
                })
              }
            >
              Fill blanks with full marks
            </button>
          )}
          {canEval && (
            <BusyButton busy={busy} className="primary" onClick={save}>
              <Icon n="check" />
              Save evaluations
            </BusyButton>
          )}
        </div>
        {!canEval && <div className="infobox mb">View only: {t.created_by_name}, the batch mentor or a head grades this activity.</div>}
        {canEval && !isA && <div className="infobox mb">Leave a student blank if absent; once any score is saved, blanks count as 0 (absent).</div>}
        <div className="tablewrap">
          <table>
            <thead>
              <tr>
                <th>Student</th>
                {isA && (
                  <>
                    <th>Submission</th>
                    <th>Submitted</th>
                  </>
                )}
                <th>Score / {num(t.max_score)}</th>
                <th>Feedback</th>
              </tr>
            </thead>
            <tbody ref={body} key={stamp}>
              {t.roster.map((r: any) => {
                const can = canEval && (!isA || r.submitted_at);
                const late = isA && r.submitted_at && t.due_date && r.submitted_at > t.due_date;
                return (
                  <tr key={r.student_id} data-s={r.student_id}>
                    <td>
                      <StudentLink id={r.student_id}>{r.name}</StudentLink>
                      <div className="small muted">{r.roll_no}</div>
                    </td>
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
                            </>
                          ) : (
                            <span className="muted">Not submitted</span>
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
                    <td>
                      <input className="score" type="number" step="0.5" min="0" max={t.max_score} defaultValue={r.score ?? ""} disabled={!can} />
                    </td>
                    <td>
                      <input className="fb" defaultValue={r.feedback || ""} disabled={!can} placeholder="optional" />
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
                        </td>
                        <td>
                          <Badge s={t.kind} />
                        </td>
                        <td>{t.created_by_name}</td>
                        <td>{t.due_date ? fmtDT(t.due_date) : "in class"}</td>
                        <td>
                          <Badge s={status(t)} />
                        </td>
                        <td className="num">{t.my_score !== null ? `${num(t.my_score)}/${num(t.max_score)}` : "–"}</td>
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
            <Badge s={t.kind} /> by {t.created_by_name} · max {num(t.max_score)}
            {t.due_date ? " · due " + fmtDT(t.due_date) : ""}
          </div>
        </div>
      </div>
      {t.description && <div className="card mb">{t.description}</div>}
      {closed && (
        <div className="card mb">
          <h2>
            Result: {num(my.score)} / {num(t.max_score)}
          </h2>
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
