"use client";

import { useParams } from "next/navigation";
import { ProjectTabs } from "@/components/ProjectTabs";
import { Empty, ErrorBox, Loading } from "@/components/States";
import { getApi, SampleApi } from "@/lib/api/client";
import { formatArea } from "@/lib/plan/geometry";
import { useAsync } from "@/lib/ui/useAsync";
import {
  formatChangeRange,
  formatChange,
  formatRange,
  KIND_LABEL,
  methodText,
  type Estimate,
  type OptionImpact,
  type Valuation,
} from "@/lib/ui/valuation";
import { formatInr } from "@/lib/ui/quotes";

export default function ValuePage() {
  const { id } = useParams<{ id: string }>();
  const api = getApi();
  const state = useAsync(async () => (api instanceof SampleApi ? api.valuation(id) : null), id);

  return (
    <div>
      <ProjectTabs projectId={id} />
      <h1 className="mb-1 text-xl font-semibold">Rent &amp; resale</h1>
      <p className="mb-4 text-sm text-stone-600">
        Likely monthly rent and resale value for this design, each as a range, worked out only from listings entered for this
        project. It is an estimate, not a valuation report.
      </p>

      {!api.isSample && (
        <Empty>Estimating needs the valuation endpoint on the API, which is not live yet (contract change request CR-23).</Empty>
      )}
      {api.isSample && state.status === "loading" && <Loading what="Loading estimates" />}
      {api.isSample && state.status === "error" && <ErrorBox error={state.error} onRetry={state.reload} />}
      {api.isSample && state.status === "ready" && state.data === null && <Empty>No sample estimate for this project.</Empty>}
      {api.isSample && state.status === "ready" && state.data !== null && <ValueView v={state.data} />}
    </div>
  );
}

function ValueView({ v }: { v: Valuation }) {
  const d = v.design;
  return (
    <div className="space-y-5" data-testid="valuation">
      <p className="text-sm">
        This design: {formatArea(d.carpet_area_m2)} carpet area, {d.bedrooms} bedroom{d.bedrooms === 1 ? "" : "s"},{" "}
        {d.bathrooms} bathroom{d.bathrooms === 1 ? "" : "s"}, {d.floors} floor{d.floors === 1 ? "" : "s"}
        {v.locality ? `, in ${v.locality}` : ""}.
      </p>

      <div className="grid gap-3 sm:grid-cols-2">
        <EstimateCard e={v.rent} />
        <EstimateCard e={v.sale} />
      </div>

      <section aria-labelledby="options-heading" className="rounded-lg border border-stone-200 bg-white p-4">
        <h2 id="options-heading" className="mb-1 font-semibold">
          What design options are worth
        </h2>
        <p className="mb-3 text-sm text-stone-600">The change against this design as drawn, as a range.</p>
        <ul className="space-y-3" data-testid="value-options">
          {v.options.map((o) => (
            <OptionRow key={`${o.option}-${o.kind}`} o={o} />
          ))}
        </ul>
      </section>

      {v.rejected_listings.length > 0 && (
        <section aria-labelledby="rejected-heading" className="rounded-lg border border-amber-200 bg-amber-50 p-4 text-sm">
          <h2 id="rejected-heading" className="mb-1 font-semibold">
            Listings not used
          </h2>
          <ul className="list-disc pl-5">
            {v.rejected_listings.map((r) => (
              <li key={r.index}>
                Listing {r.id ?? r.index}: {r.reason}
              </li>
            ))}
          </ul>
        </section>
      )}

      <ul className="list-disc space-y-1 pl-5 text-xs text-stone-600" data-testid="value-notes">
        {v.notes.map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>
    </div>
  );
}

function EstimateCard({ e }: { e: Estimate }) {
  const title = KIND_LABEL[e.kind];
  return (
    <section className="rounded-lg border border-stone-200 bg-white p-4" data-testid={`estimate-${e.kind}`} aria-label={title}>
      <h2 className="text-sm font-medium text-stone-600">{title}</h2>
      {e.available ? (
        <>
          <p className="mt-1 text-2xl font-semibold tabular-nums" data-testid={`estimate-${e.kind}-range`}>
            {formatRange(e.low_inr, e.high_inr)}
          </p>
          <p className="text-sm text-stone-600">
            Middle {formatInr(e.middle_inr)}
            {e.kind === "rent" ? " a month" : ""}; {methodText(e)}.
          </p>
          <p className="mt-2 text-xs text-stone-600" data-testid={`estimate-${e.kind}-basis`}>
            Based on {e.basis.listings} listing{e.basis.listings === 1 ? "" : "s"} in {e.basis.localities.join(", ")} (
            {e.basis.area_range_m2[0]} to {e.basis.area_range_m2[1]} m²). Source: {e.basis.sources.join("; ")}.
          </p>
          {e.notes.length > 0 && (
            <ul className="mt-2 list-disc pl-5 text-xs text-amber-800">
              {e.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </>
      ) : (
        <p className="mt-1 text-sm" data-testid={`estimate-${e.kind}-missing`}>
          No estimate: {e.reason}.
        </p>
      )}
    </section>
  );
}

function OptionRow({ o }: { o: OptionImpact }) {
  const what = o.kind === "rent" ? "monthly rent" : "resale value";
  return (
    <li className="text-sm" data-testid={`option-${o.option}-${o.kind}`}>
      <p className="font-medium">
        {o.label}: {what}
      </p>
      {o.available ? (
        <>
          <p className="tabular-nums">
            {formatChangeRange(o.low_inr, o.high_inr)} <span className="text-stone-600">(middle {formatChange(o.middle_inr)})</span>
          </p>
          <p className="text-xs text-stone-600">{o.assumption}</p>
        </>
      ) : (
        <p className="text-stone-600">Not worked out: {o.reason}.</p>
      )}
    </li>
  );
}
