import { useQuery } from "@tanstack/react-query";
import { Link, useSearchParams } from "react-router-dom";
import { useSession } from "../auth";
import { EmptyState, Loaded } from "../components/ui";
import { Champ, LbTable } from "../components/widgets";
import { api } from "../lib/api";
import { cls, num } from "../lib/format";
import { BatchOptions } from "./manageModals";
import { TeamRanking } from "./Groups";

export function Leaderboard() {
  const { meta, institute } = useSession();
  const [qs, setQs] = useSearchParams();
  const scope = qs.get("scope") || "skillage",
    id = qs.get("id") || "",
    mode = qs.get("mode") || "";
  const p = new URLSearchParams({ scope, limit: "50" });
  if (id) p.set("id", id);
  if (mode) p.set("mode", mode);
  const team = scope === "team";
  const needsId = scope !== "skillage" && !id;
  const lq = useQuery({
    queryKey: ["leaderboard", p.toString()],
    queryFn: () => (team ? api<any>(`/api/batches/${id}/groups`).then((r) => r.ranking) : api<any[]>("/api/leaderboard?" + p)),
    enabled: !needsId,
    placeholderData: (prev) => prev,
  });
  const tq = useQuery({ queryKey: ["groups", id], queryFn: () => api<any>(`/api/batches/${id}/groups`), enabled: team && !!id });
  const bq = useQuery({ queryKey: ["best"], queryFn: () => api("/api/best") });
  const go = (o: Record<string, string>) => {
    const n = new URLSearchParams({ scope, ...(id ? { id } : {}), ...(mode ? { mode } : {}), ...o });
    [...n.keys()].forEach((k) => !n.get(k) && n.delete(k));
    setQs(n);
  };
  const q = { data: bq.data && (needsId || lq.data) ? { best: bq.data, list: needsId ? [] : lq.data! } : undefined, error: bq.error || lq.error, isLoading: false };
  return (
    <Loaded q={q}>
      {({ best, list }: any) => (
        <>
          <div className="head">
            <div>
              <h1>Best students</h1>
              <div className="muted">Ranks combine three categories: <b>Modules</b> (monthly module evaluations), <b>Activity hour</b> (assignments, class activities, timeliness) and <b>Attendance</b>. Department and {institute} rankings also blend in each student's rank inside their own batch, for fairness.</div>
            </div>
          </div>
          <div className="grid g3 mb">
            <Champ title={`${institute} champion`} s={best.skillage} sub={best.skillage && best.skillage.department_name} />
            <Champ title="Online champion" s={best.online} />
            <Champ title="Offline champion" s={best.offline} />
          </div>
          <div className="tabs">
            {[
              ["skillage", `Whole ${institute}`],
              ["department", "By department"],
              ["batch", "By batch"],
              ["team", "By team"],
            ].map(([k, l]) => (
              <Link key={k} to={`/leaderboard?scope=${k}`} className={cls(scope === k && "active")}>
                {l}
              </Link>
            ))}
          </div>
          <div className="card mb">
            <div className="filters">
              {scope !== "skillage" && (
                <select value={id} onChange={(e) => go({ id: e.target.value })}>
                  <option value="">Choose…</option>
                  {scope === "department" ? (
                    meta.departments.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.name}
                      </option>
                    ))
                  ) : (
                    <BatchOptions meta={meta} />
                  )}
                </select>
              )}
              {scope !== "batch" && !team && (
                <div className="seg">
                  {[
                    ["", "All"],
                    ["online", "Online"],
                    ["offline", "Offline"],
                  ].map(([k, l]) => (
                    <button key={k} className={cls(mode === k && "on")} onClick={() => go({ mode: k })}>
                      {l}
                    </button>
                  ))}
                </div>
              )}
              <span className="spacer" />
              <span className="small muted" hidden={team}>
                Eligible: ≥ {num(meta.settings.min_closed_tasks, 0)} evaluated activities and ≥ {num(meta.settings.min_completion * 100, 0)}% completion
              </span>
            </div>
          </div>
          <div className="card">
            {needsId ? (
              <EmptyState msg={team ? "Choose a batch above to see how its teams rank." : "Choose a " + scope + " above to see its ranking."} ic="trophy" />
            ) : team ? (
              <TeamRanking list={list} mine={tq.data?.my_group_id} links={!!tq.data?.ungrouped} />
            ) : (
              <LbTable list={list} showDept={scope !== "batch"} />
            )}
          </div>
        </>
      )}
    </Loaded>
  );
}
