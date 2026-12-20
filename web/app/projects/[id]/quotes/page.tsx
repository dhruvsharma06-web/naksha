"use client";

import { useParams } from "next/navigation";
import { BudgetPanel } from "@/components/cost/BudgetPanel";
import { CounterOfferPanel } from "@/components/cost/CounterOfferPanel";
import { ProjectTabs } from "@/components/ProjectTabs";
import { Empty, ErrorBox, Loading } from "@/components/States";
import { getApi, SampleApi } from "@/lib/api/client";
import {
  formatInr,
  formatRate,
  lineNotes,
  lineStatusLabel,
  type CheckedLine,
  type CounterOffer,
  type LineStatus,
  type QuoteCheck,
} from "@/lib/ui/quotes";
import { safeHttpUrl } from "@/lib/ui/safe";
import { useAsync } from "@/lib/ui/useAsync";

const BADGE: Record<LineStatus, string> = {
  above_range: "bg-red-100 text-red-800",
  within_range: "bg-green-100 text-green-800",
  below_range: "bg-sky-100 text-sky-800",
  no_match: "bg-stone-100 text-stone-700",
  no_benchmark: "bg-stone-100 text-stone-700",
  not_in_boq: "bg-stone-100 text-stone-700",
  unit_mismatch: "bg-stone-100 text-stone-700",
  bad_line: "bg-stone-100 text-stone-700",
};

export default function QuotesPage() {
  const { id } = useParams<{ id: string }>();
  const api = getApi();
  const state = useAsync(async () => (api instanceof SampleApi ? api.quoteCheck(id) : null), id);

  return (
    <div>
      <ProjectTabs projectId={id} />
      <h1 className="mb-1 text-xl font-semibold">Quotes</h1>
      <p className="mb-4 text-sm text-stone-500">
        Each line of a contractor&apos;s quote is matched to your BOQ and checked against published schedule rates. Nothing is sent to
        the contractor unless you approve it.
      </p>

      {!api.isSample && (
        <Empty>
          Checking a quote needs the quote upload and the quote job on the API, which are not live yet (contract change requests
          CR-15 and CR-21).
        </Empty>
      )}
      {api.isSample && state.status === "loading" && <Loading what="Loading quote check" />}
      {api.isSample && state.status === "error" && <ErrorBox error={state.error} onRetry={state.reload} />}
      {api.isSample && state.status === "ready" && state.data === null && <Empty>No sample quote for this project.</Empty>}
      {api.isSample && state.status === "ready" && state.data !== null && (
        <QuoteView projectId={id} check={state.data.check} offer={state.data.negotiation} />
      )}
    </div>
  );
}

function QuoteView({ projectId, check, offer }: { projectId: string; check: QuoteCheck; offer: CounterOffer | null }) {
  const t = check.totals;
  return (
    <div className="space-y-5" data-testid="quote-check">
      <p className="text-sm">
        Quote from <strong>{check.vendor ?? "an unnamed contractor"}</strong>, {t.lines} lines, {formatInr(t.quoted_inr)} in total.
      </p>

      <dl className="grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="quote-totals">
        <Stat label="Lines above range" value={String(t.above_range)} testId="stat-above" />
        <Stat label="Above the range by" value={formatInr(t.gap_inr)} testId="stat-gap" />
        <Stat label="Saving at schedule rates" value={formatInr(t.over_median_inr)} testId="stat-saving" />
        <Stat label="Lines not checked" value={String(t.not_checked)} testId="stat-unchecked" />
      </dl>

      <BudgetPanel key={projectId} projectId={projectId} check={check} />

      <div className="overflow-x-auto rounded-lg border border-stone-200 bg-white">
        <table className="w-full text-sm">
          <thead className="bg-stone-100 text-left text-xs uppercase text-stone-600">
            <tr>
              <th className="px-3 py-2">#</th>
              <th className="px-3 py-2">Quote line</th>
              <th className="px-3 py-2 text-right">Quoted rate</th>
              <th className="px-3 py-2">Benchmark range</th>
              <th className="px-3 py-2">Check</th>
            </tr>
          </thead>
          <tbody>
            {check.lines.map((line) => (
              <LineRow key={line.line_no} line={line} />
            ))}
          </tbody>
        </table>
      </div>

      <ul className="list-disc space-y-1 pl-5 text-xs text-stone-500" data-testid="quote-notes">
        {check.notes.map((n) => (
          <li key={n}>{n}</li>
        ))}
      </ul>

      {offer ? (
        <CounterOfferPanel offer={offer} vendor={check.vendor} />
      ) : (
        <Empty>No line is above the range, so there is no counter-offer to draft.</Empty>
      )}
    </div>
  );
}

function LineRow({ line }: { line: CheckedLine }) {
  const b = line.benchmark;
  const sourceHref = b ? safeHttpUrl(b.source_url) : null;
  const notes = lineNotes(line);
  return (
    <tr className="border-t border-stone-100 align-top" data-testid={`quote-line-${line.line_no}`} data-status={line.status}>
      <td className="px-3 py-2 tabular-nums">{line.line_no}</td>
      <td className="px-3 py-2">
        {line.description}
        <div className="text-xs text-stone-500">
          {line.quantity.toLocaleString("en-IN")} {line.unit}
          {line.boq_item ? ` · BOQ: ${line.boq_item}` : ""}
        </div>
        {notes.map((n) => (
          <div key={n} className="text-xs text-amber-800">
            {n}
          </div>
        ))}
      </td>
      <td className="px-3 py-2 text-right tabular-nums">
        {formatRate(line.rate_inr)}/{line.unit}
      </td>
      <td className="px-3 py-2 text-xs">
        {b ? (
          <>
            <div className="tabular-nums">
              {formatRate(b.low_inr)} – {formatRate(b.high_inr)} per {b.unit}
            </div>
            <div className="text-stone-500">
              {sourceHref ? (
                <a href={sourceHref} target="_blank" rel="noopener noreferrer" className="underline">
                  {b.source}
                </a>
              ) : (
                b.source
              )}
            </div>
          </>
        ) : (
          <span className="text-stone-500">none</span>
        )}
      </td>
      <td className="px-3 py-2">
        <span className={`inline-block rounded px-2 py-0.5 text-xs font-medium ${BADGE[line.status]}`}>{lineStatusLabel(line.status)}</span>
        {line.status === "above_range" && line.gap_inr !== undefined && line.gap_pct !== undefined && (
          <div className="mt-1 text-xs text-red-800" data-testid={`quote-gap-${line.line_no}`}>
            {formatInr(line.gap_inr)} ({line.gap_pct}%) over
          </div>
        )}
      </td>
    </tr>
  );
}

function Stat({ label, value, testId }: { label: string; value: string; testId: string }) {
  return (
    <div className="rounded-lg border border-stone-200 bg-white p-3">
      <dt className="text-xs text-stone-500">{label}</dt>
      <dd className="text-lg font-semibold tabular-nums" data-testid={testId}>
        {value}
      </dd>
    </div>
  );
}
