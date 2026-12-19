"use client";

import { useParams } from "next/navigation";
import { PlanView2D } from "@/components/PlanView2D";
import { ProjectTabs } from "@/components/ProjectTabs";
import { Empty, ErrorBox, Loading } from "@/components/States";
import { getApi, SampleApi } from "@/lib/api/client";
import { formatInr } from "@/lib/ui/quotes";
import { CHANGE_LABEL, roomName, type Renovation } from "@/lib/ui/renovation";
import { useAsync } from "@/lib/ui/useAsync";
import { formatRange } from "@/lib/ui/valuation";

export default function RenovationPage() {
  const { id } = useParams<{ id: string }>();
  const api = getApi();
  const state = useAsync(async () => (api instanceof SampleApi ? api.renovation(id) : null), id);

  return (
    <div>
      <ProjectTabs projectId={id} />
      <h1 className="mb-1 text-xl font-semibold">Renovation</h1>
      <p className="mb-4 text-sm text-stone-600">
        A draft plan of an existing home from the owner&apos;s room measurements, and the cost of the changes the owner wants,
        priced from a cited schedule of rates. Check the draft against the home before relying on it.
      </p>

      {!api.isSample && (
        <Empty>Renovation needs the renovation endpoint on the API, which is not live yet (contract change request CR-24).</Empty>
      )}
      {api.isSample && state.status === "loading" && <Loading what="Loading the renovation" />}
      {api.isSample && state.status === "error" && <ErrorBox error={state.error} onRetry={state.reload} />}
      {api.isSample && state.status === "ready" && state.data === null && <Empty>No sample renovation for this project.</Empty>}
      {api.isSample && state.status === "ready" && state.data !== null && <RenovationView r={state.data} />}
    </div>
  );
}

function RenovationView({ r }: { r: Renovation }) {
  const floor = r.plan.floors[0];
  const problems = [...r.validation.errors.map((e) => e.message), ...r.warnings];
  return (
    <div className="space-y-5" data-testid="renovation">
      <section aria-labelledby="draft-heading" className="rounded-lg border border-stone-200 bg-white p-4">
        <h2 id="draft-heading" className="mb-1 font-semibold">
          Draft plan from the sketch
        </h2>
        <p className="mb-3 text-sm" data-testid="renovation-check">
          {r.valid ? "The draft passes the plan checks." : "The draft does not pass the plan checks yet; fix it in the editor."}{" "}
          Rooms: {floor.rooms.map((room) => roomName(r, room.id)).join(", ")}.
        </p>
        <PlanView2D floor={floor} className="h-[45vh] w-full" />
        {problems.length > 0 && (
          <ul className="mt-3 list-disc pl-5 text-sm text-amber-800" data-testid="renovation-warnings">
            {problems.map((p) => (
              <li key={p}>{p}</li>
            ))}
          </ul>
        )}
      </section>

      {r.pricing && (
        <section aria-labelledby="changes-heading" className="rounded-lg border border-stone-200 bg-white p-4">
          <h2 id="changes-heading" className="mb-1 font-semibold">
            Cost of the changes
          </h2>
          <p className="mb-3 text-lg font-semibold tabular-nums" data-testid="renovation-total">
            {formatRange(r.pricing.totals.low_inr, r.pricing.totals.high_inr)}{" "}
            <span className="text-sm font-normal text-stone-600">(middle {formatInr(r.pricing.totals.median_inr)})</span>
          </p>
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm" data-testid="renovation-lines">
              <caption className="sr-only">Priced changes</caption>
              <thead className="text-stone-600">
                <tr>
                  <th scope="col" className="py-1 pr-3 font-medium">Change</th>
                  <th scope="col" className="py-1 pr-3 font-medium">Item</th>
                  <th scope="col" className="py-1 pr-3 text-right font-medium">Quantity</th>
                  <th scope="col" className="py-1 text-right font-medium">Cost range</th>
                </tr>
              </thead>
              <tbody>
                {r.pricing.lines.map((l) => (
                  <tr key={`${l.change}-${l.item}`} className="border-t border-stone-100 align-top">
                    <td className="py-1 pr-3">
                      {CHANGE_LABEL[l.kind] ?? l.kind}, {roomName(r, l.room)}
                    </td>
                    <td className="py-1 pr-3">
                      {l.item}
                      <span className="block text-xs text-stone-600">{l.rate.source}</span>
                    </td>
                    <td className="py-1 pr-3 text-right tabular-nums">
                      {l.quantity} {l.unit === "m2" ? "m²" : l.unit === "m3" ? "m³" : l.unit}
                    </td>
                    <td className="py-1 text-right tabular-nums">{formatRange(l.low_inr, l.high_inr)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {r.pricing.not_priced.length > 0 && (
            <ul className="mt-3 list-disc pl-5 text-sm" data-testid="renovation-not-priced">
              {r.pricing.not_priced.map((n) => (
                <li key={`${n.room}-${n.kind}`}>
                  Not priced: {CHANGE_LABEL[n.kind] ?? n.kind}, {roomName(r, n.room)}. {n.reason}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      <p className="text-sm text-stone-600" data-testid="renovation-photos">
        Photo notes on room condition need the live photo model and are not shown in sample mode.
      </p>

      <ul className="list-disc space-y-1 pl-5 text-xs text-stone-600" data-testid="renovation-notes">
        {[...r.notes, ...(r.pricing?.notes ?? [])].map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
    </div>
  );
}
