"use client";

import { useParams } from "next/navigation";
import { ProjectTabs } from "@/components/ProjectTabs";
import { Empty, ErrorBox, Loading } from "@/components/States";
import { getApi } from "@/lib/api/client";
import { groupByStage, stageLabel } from "@/lib/ui/forms";
import { useAsync } from "@/lib/ui/useAsync";

export default function BoqPage() {
  const { id } = useParams<{ id: string }>();
  const state = useAsync(() => getApi().getBoq(id), id);
  return (
    <div>
      <ProjectTabs projectId={id} />
      <h1 className="mb-1 text-xl font-semibold">Bill of quantities</h1>
      <p className="mb-4 text-sm text-stone-500">Quantities measured from the design. Prices come from your quotes.</p>
      {state.status === "loading" && <Loading what="Loading BOQ" />}
      {state.status === "error" && <ErrorBox error={state.error} onRetry={state.reload} />}
      {state.status === "ready" && state.data.length === 0 && <Empty>No BOQ for this project yet.</Empty>}
      {state.status === "ready" && state.data.length > 0 && (
        <div className="space-y-6" data-testid="boq">
          {groupByStage(state.data).map(([stage, items]) => (
            <section key={stage}>
              <h2 className="mb-2 font-medium">{stageLabel(stage)}</h2>
              <div className="overflow-x-auto rounded-lg border border-stone-200 bg-white">
                <table className="w-full text-sm">
                  <thead className="bg-stone-100 text-left text-xs uppercase text-stone-600">
                    <tr>
                      <th className="px-3 py-2">Item</th>
                      <th className="px-3 py-2 text-right">Quantity</th>
                      <th className="px-3 py-2">Unit</th>
                    </tr>
                  </thead>
                  <tbody>
                    {items.map((it, i) => (
                      <tr key={`${it.item}-${i}`} className="border-t border-stone-100">
                        <td className="px-3 py-2">{it.item}</td>
                        <td className="px-3 py-2 text-right tabular-nums">{it.quantity.toLocaleString("en-IN", { maximumFractionDigits: 2 })}</td>
                        <td className="px-3 py-2">{it.unit}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          ))}
        </div>
      )}
    </div>
  );
}
