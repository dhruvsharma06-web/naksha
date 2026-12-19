"use client";

import { useParams } from "next/navigation";
import { ProjectTabs } from "@/components/ProjectTabs";
import { Empty, ErrorBox, Loading } from "@/components/States";
import { getApi } from "@/lib/api/client";
import { useAsync } from "@/lib/ui/useAsync";

export default function CarePage() {
  const { id } = useParams<{ id: string }>();
  const state = useAsync(() => getApi().getCare(id), id);
  return (
    <div>
      <ProjectTabs projectId={id} />
      <h1 className="mb-4 text-xl font-semibold">Construction stages and home care</h1>
      {state.status === "loading" && <Loading what="Loading plan" />}
      {state.status === "error" && <ErrorBox error={state.error} onRetry={state.reload} />}
      {state.status === "ready" && (
        <div className="grid gap-6 md:grid-cols-2">
          <section>
            <h2 className="mb-2 font-medium">Stages</h2>
            {state.data.stages.length === 0 ? <Empty>No stage plan yet.</Empty> : (
              <ol className="space-y-2">
                {state.data.stages.map((s) => (
                  <li key={s.stage} className="rounded-md border border-stone-200 bg-white p-3 text-sm">
                    <p className="font-medium capitalize">{s.stage.replace(/_/g, " ")}</p>
                    <p className="text-stone-500">{s.planned_start} → {s.planned_end} · crew {s.crew_size}{s.actual_end ? ` · done ${s.actual_end}` : ""}</p>
                  </li>
                ))}
              </ol>
            )}
          </section>
          <section>
            <h2 className="mb-2 font-medium">Care tasks</h2>
            {state.data.care_tasks.length === 0 ? <Empty>No care tasks yet.</Empty> : (
              <ul className="space-y-2">
                {state.data.care_tasks.map((t, i) => (
                  <li key={i} className="rounded-md border border-stone-200 bg-white p-3 text-sm">
                    <p className="font-medium">{t.task}</p>
                    <p className="text-stone-500">Every {t.interval_months} months · next {t.next_due}{t.est_cost_inr != null ? ` · ~₹${t.est_cost_inr.toLocaleString("en-IN")}` : ""}</p>
                    <p className="text-xs text-stone-500">Source: {t.source_citation}</p>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>
      )}
    </div>
  );
}
