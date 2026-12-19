import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useParams } from "react-router-dom";
import { useChanged } from "../auth";
import { Icon } from "../components/Icon";
import { useModal, useToast } from "../components/overlay";
import { BackButton, BusyButton, EmptyState, Loaded, StudentLink, useBusy } from "../components/ui";
import { api, del, post, put } from "../lib/api";

// A batch's class groups. The batch mentor splits the class into named groups (usually 4 or 5), each with a
// leader; group-wise activities are then graded once per group. Heads can manage them too; other staff read them.

type Student = { id: number; name: string; roll_no?: string };
type Group = { id: number; name: string; leader_id: number | null; leader_name: string | null; members: Student[] };

function GroupModal({ bid, g, groups, ungrouped, close }: { bid: number; g?: Group; groups: Group[]; ungrouped: Student[]; close: () => void }) {
  const toast = useToast();
  const changed = useChanged();
  const [busy, run] = useBusy();
  const [name, setName] = useState(g?.name || `Group ${groups.length + 1}`);
  const [ids, setIds] = useState<number[]>(g?.members.map((m) => m.id) || []);
  const [leader, setLeader] = useState<string>(g?.leader_id ? String(g.leader_id) : "");
  const [text, setText] = useState("");
  // everyone in the batch: this group's members first, then students with no group, then other groups' members
  const where: Record<number, string> = {};
  groups.forEach((x) => x.id !== g?.id && x.members.forEach((m) => (where[m.id] = x.name)));
  const all: Student[] = [...(g?.members || []), ...ungrouped, ...groups.filter((x) => x.id !== g?.id).flatMap((x) => x.members)];
  const ql = text.trim().toLowerCase();
  const shown = all.filter((s) => !ql || (s.name + " " + (s.roll_no || "")).toLowerCase().includes(ql));
  const chosen = all.filter((s) => ids.includes(s.id));
  const toggle = (id: number, on: boolean) => {
    setIds(on ? [...ids, id] : ids.filter((x) => x !== id));
    if (!on && String(id) === leader) setLeader("");
  };
  return (
    <>
      <h2>{g ? `Edit ${g.name}` : "New group"}</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!ids.length) return toast("Choose the group's members.", "error");
          if (!leader) return toast("Choose a group leader.", "error");
          run(async () => {
            try {
              const body = { name, leader_id: Number(leader), member_ids: ids };
              await (g ? put(`/api/groups/${g.id}`, body) : post(`/api/batches/${bid}/groups`, body));
              toast(g ? "Group saved" : "Group created");
              close();
              await changed();
            } catch (err: any) {
              toast(err.message, "error");
            }
          });
        }}
      >
        <div className="form-grid">
          <div className="field">
            <label>Group name</label>
            <input value={name} required maxLength={60} autoFocus onChange={(e) => setName(e.target.value)} placeholder="e.g. Falcons" />
          </div>
          <div className="field">
            <label>Leader</label>
            <select value={leader} required onChange={(e) => setLeader(e.target.value)}>
              <option value="">{chosen.length ? "Choose the leader" : "Choose members first"}</option>
              {chosen.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.name}
                </option>
              ))}
            </select>
          </div>
        </div>
        <div className="field">
          <label>
            Members <span className="muted">({ids.length} chosen)</span>
          </label>
          <input type="search" placeholder="Search name or roll no" value={text} onChange={(e) => setText(e.target.value)} className="mb" />
          <div className="mod-pick group-pick">
            {shown.length ? (
              shown.map((s) => (
                <label className="checkline" key={s.id}>
                  <input type="checkbox" checked={ids.includes(s.id)} onChange={(e) => toggle(s.id, e.target.checked)} />
                  <span>
                    {s.name}
                    {s.roll_no ? <span className="small muted"> · {s.roll_no}</span> : null}
                    {where[s.id] && (
                      <span className="small muted">
                        {" "}
                        · in {where[s.id]}
                        {ids.includes(s.id) ? " (moves here)" : ""}
                      </span>
                    )}
                  </span>
                </label>
              ))
            ) : (
              <div className="small muted">Nothing matches.</div>
            )}
          </div>
        </div>
        <div className="modal-actions">
          <button type="button" onClick={close}>
            Cancel
          </button>
          <BusyButton busy={busy} className="primary">
            <Icon n="check" />
            {g ? "Save group" : "Create group"}
          </BusyButton>
        </div>
      </form>
    </>
  );
}

export function GroupsPage() {
  const { id } = useParams();
  const bid = Number(id);
  const toast = useToast();
  const changed = useChanged();
  const { open, confirm } = useModal();
  const [busy, run] = useBusy();
  const [count, setCount] = useState("5");
  const q = useQuery({ queryKey: ["groups", bid], queryFn: () => api<any>(`/api/batches/${bid}/groups`) });
  return (
    <Loaded q={q}>
      {(r) => {
        const groups: Group[] = r.groups;
        const ungrouped: Student[] = r.ungrouped || [];
        const edit = (g?: Group) => open((c) => <GroupModal bid={bid} g={g} groups={groups} ungrouped={ungrouped} close={c} />);
        return (
          <>
            <BackButton />
            <div className="head">
              <div>
                <h1>{r.batch.name}: groups</h1>
                <div className="muted">
                  {groups.length} group{groups.length === 1 ? "" : "s"}
                  {r.ungrouped ? ` · ${ungrouped.length} student${ungrouped.length === 1 ? "" : "s"} not in a group` : ""}
                  {r.mentor !== undefined ? ` · Mentor: ${r.mentor || "none"}` : ""}. Group-wise activities are graded once per group, and every member gets the group's mark.
                </div>
              </div>
              {r.can_manage && (
                <div className="row">
                  <button className="primary" onClick={() => edit()}>
                    <Icon n="plus" />
                    New group
                  </button>
                </div>
              )}
            </div>
            {r.can_manage && ungrouped.length > 0 && (
              <div className="card mb">
                <div className="card-h">
                  <h2>
                    <Icon n="users" />
                    Split the class into groups
                  </h2>
                </div>
                <form
                  className="row"
                  style={{ gap: 8, flexWrap: "wrap" }}
                  onSubmit={(e) => {
                    e.preventDefault();
                    run(async () => {
                      try {
                        const x = await post(`/api/batches/${bid}/groups/auto`, { count: Number(count) });
                        toast(`${x.created} groups created. Rename them and change leaders as you like.`);
                        await changed();
                      } catch (err: any) {
                        toast(err.message, "error");
                      }
                    });
                  }}
                >
                  <span>
                    Divide the {ungrouped.length} student{ungrouped.length === 1 ? "" : "s"} with no group at random into
                  </span>
                  <select value={count} style={{ width: "auto" }} onChange={(e) => setCount(e.target.value)} aria-label="Number of groups">
                    {[2, 3, 4, 5, 6, 7, 8, 10].map((n) => (
                      <option key={n} value={n}>
                        {n} groups
                      </option>
                    ))}
                  </select>
                  <BusyButton busy={busy}>Split</BusyButton>
                  <span className="small muted">or create each group yourself with New group.</span>
                </form>
              </div>
            )}
            {groups.length > 0 && (
              <div className="card mb">
                <div className="card-h">
                  <h2>
                    <Icon n="trophy" />
                    Team ranking
                  </h2>
                </div>
                <TeamRanking list={r.ranking || []} mine={r.my_group_id} links={!!r.ungrouped} />
              </div>
            )}
            {groups.length ? (
              <div className="grid g3 mb group-grid">
                {groups.map((g) => (
                  <div className={"card" + (r.my_group_id === g.id ? " group-mine" : "")} key={g.id}>
                    <div className="card-h">
                      <h2>
                        <Icon n="users" />
                        {g.name}
                      </h2>
                      {r.my_group_id === g.id && <span className="badge b-evaluated">Your group</span>}
                      <span className="spacer" />
                      <span className="small muted">{g.members.length} members</span>
                    </div>
                    <div className="small mb">
                      Leader: <b>{g.leader_name || <span className="muted">not chosen</span>}</b>
                    </div>
                    {g.members.map((m) => (
                      <div className="list-row" key={m.id}>
                        <div className="grow">
                          {r.ungrouped ? <StudentLink id={m.id}>{m.name}</StudentLink> : m.name}
                          {m.id === g.leader_id && <span className="badge b-good" style={{ marginLeft: 6 }}>Leader</span>}
                        </div>
                        <span className="small muted">{m.roll_no}</span>
                      </div>
                    ))}
                    {!g.members.length && <div className="small muted">No members.</div>}
                    {r.can_manage && (
                      <div className="row" style={{ marginTop: 10, gap: 6 }}>
                        <button className="sm" onClick={() => edit(g)}>
                          Edit
                        </button>
                        <button
                          className="sm ghost danger"
                          aria-label={`Delete ${g.name}`}
                          onClick={() =>
                            confirm(`Delete ${g.name}?`, "Its students become ungrouped. Marks already given stay with each student.", "Delete group", async () => {
                              await del(`/api/groups/${g.id}`);
                              toast("Group deleted");
                              await changed();
                            })
                          }
                        >
                          <Icon n="trash" />
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            ) : (
              <div className="card mb">
                <EmptyState
                  msg={r.can_manage ? "No groups yet. Split the class at random above, or create each group with New group." : "The batch mentor hasn't created groups yet."}
                  ic="users"
                />
              </div>
            )}
            {ungrouped.length > 0 && groups.length > 0 && (
              <div className="card">
                <h3>Not in a group</h3>
                <div className="tags" style={{ maxWidth: "none" }}>
                  {ungrouped.map((s) => (
                    <span className="chip-tag" key={s.id} style={{ paddingRight: 10 }}>
                      {s.name}
                    </span>
                  ))}
                </div>
              </div>
            )}
          </>
        );
      }}
    </Loaded>
  );
}

export type TeamRank = {
  id: number;
  name: string;
  leader_name: string | null;
  members: number;
  scored: number;
  score: number | null;
  group_activity_pct: number | null;
  group_activities: number;
  position: number | null;
  best: { id: number; name: string; score: number } | null;
};

/** A batch's teams ranked by their members' average overall score (Groups page and Best students → By team). */
export function TeamRanking({ list, mine, links }: { list: TeamRank[]; mine?: number | null; links?: boolean }) {
  if (!list.length) return <EmptyState msg="This batch has no groups yet." ic="users" />;
  return (
    <>
      <div className="tablewrap">
        <table>
          <thead>
            <tr>
              <th className="num">#</th>
              <th>Team</th>
              <th>Leader</th>
              <th className="num">Average score</th>
              <th className="num">Group activities</th>
              <th>Best member</th>
            </tr>
          </thead>
          <tbody>
            {list.map((g) => (
              <tr key={g.id} className={g.id === mine ? "group-mine" : undefined}>
                <td className="num">{g.position ? <b>{g.position === 1 ? "🏆 1" : g.position}</b> : "–"}</td>
                <td>
                  <b>{g.name}</b>
                  {g.id === mine && <span className="badge b-evaluated" style={{ marginLeft: 6 }}>Your team</span>}
                  <div className="small muted">
                    {g.members} member{g.members === 1 ? "" : "s"}
                    {g.scored < g.members ? ` · ${g.scored} scored` : ""}
                  </div>
                </td>
                <td>{g.leader_name || <span className="muted">–</span>}</td>
                <td className="num">{g.score !== null ? <b>{g.score.toFixed(1)}</b> : <span className="muted">no scores yet</span>}</td>
                <td className="num">
                  {g.group_activity_pct !== null ? `${g.group_activity_pct.toFixed(0)}%` : "–"}
                  {g.group_activities > 0 && <div className="small muted">{g.group_activities} graded</div>}
                </td>
                <td>
                  {g.best ? (
                    <>
                      {links ? <StudentLink id={g.best.id}>{g.best.name}</StudentLink> : g.best.name} <span className="small muted">{g.best.score.toFixed(1)}</span>
                    </>
                  ) : (
                    "–"
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="small muted" style={{ marginTop: 8 }}>
        Ranked by the average overall score of the team's members (Modules, Activity hour and Attendance); ties go to the better group-activity mark.
      </div>
    </>
  );
}

/** A student's group (dashboard card). */
export function MyGroupCard() {
  const q = useQuery({ queryKey: ["my-groups"], queryFn: () => api<any[]>("/api/me/groups") });
  if (!q.data?.length) return null;
  return (
    <>
      {q.data.map((g) => (
        <div className="card" key={g.id}>
          <div className="card-h">
            <h2>
              <Icon n="users" />
              My group: {g.name}
            </h2>
          </div>
          <div className="small mb">
            Leader: <b>{g.leader_name || "not chosen"}</b>
          </div>
          <div className="tags" style={{ maxWidth: "none" }}>
            {g.members.map((m: any) => (
              <span className="chip-tag" key={m.id} style={{ paddingRight: 10 }}>
                {m.name}
                {m.id === g.leader_id ? " ★" : ""}
              </span>
            ))}
          </div>
        </div>
      ))}
    </>
  );
}
