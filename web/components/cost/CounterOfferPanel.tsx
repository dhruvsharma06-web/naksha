"use client";

import { useState } from "react";
import { getApi } from "@/lib/api/client";
import { formatInr, formatRate, type CounterOffer } from "@/lib/ui/quotes";

/**
 * The counter-offer draft and the owner's approval. Nothing is sent until the owner presses
 * Approve and then confirms; the API sends it only after recording that approval
 * (POST /negotiations/{id}/approve). The draft text cannot be edited here yet: the approve call
 * does not carry the text the owner approved (CR-1), so an edit would not be what gets sent.
 */
export function CounterOfferPanel({ offer, vendor }: { offer: CounterOffer; vendor: string | null }) {
  const api = getApi();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<{ sent: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);

  const id = offer.negotiation_id;
  const canApprove = !api.isSample && typeof id === "string" && id.length > 0 && result === null;
  const to = vendor ?? "the contractor";

  async function approve() {
    if (!canApprove || busy || !id) return;
    setBusy(true);
    setError(null);
    try {
      setResult(await api.approveNegotiation(id));
      setConfirming(false);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="rounded-lg border border-stone-200 bg-white p-4" data-testid="counter-offer">
      <h2 className="mb-1 font-semibold">Counter-offer draft</h2>
      <p className="mb-3 text-sm text-stone-600">
        Proposes the schedule rate for each line above range. If {to} agrees, the quote comes down by{" "}
        <strong data-testid="counter-saving">{formatInr(offer.saving_inr)}</strong>.
      </p>

      <div className="mb-3 overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs uppercase text-stone-500">
            <tr>
              <th className="py-1 pr-3">Line</th>
              <th className="py-1 pr-3 text-right">Quoted</th>
              <th className="py-1 pr-3 text-right">Proposed</th>
              <th className="py-1 text-right">Saving</th>
            </tr>
          </thead>
          <tbody>
            {offer.lines.map((l) => (
              <tr key={l.line_no} className="border-t border-stone-100 align-top">
                <td className="py-1 pr-3">
                  {l.line_no}. {l.description}
                  <div className="text-xs text-stone-500">{l.source}</div>
                </td>
                <td className="py-1 pr-3 text-right tabular-nums">
                  {formatRate(l.quoted_rate_inr)}/{l.unit}
                </td>
                <td className="py-1 pr-3 text-right tabular-nums">
                  {formatRate(l.proposed_rate_inr)}/{l.unit}
                </td>
                <td className="py-1 text-right tabular-nums">{formatInr(l.saving_inr)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <label className="mb-1 block text-sm font-medium" htmlFor="counter-message">
        Message to {to}
      </label>
      <textarea
        id="counter-message"
        readOnly
        value={offer.draft_message}
        rows={10}
        className="w-full rounded-md border border-stone-300 bg-stone-50 px-3 py-2 font-mono text-xs"
        data-testid="counter-message"
      />
      <p className="mt-1 text-xs text-stone-500">
        Editing the text before approval needs a contract change (CR-1), so the message is shown as drafted.
      </p>

      {api.isSample && (
        <p className="mt-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900" data-testid="counter-sample-note">
          Sample mode: this draft is not sent anywhere, and approving needs the live API.
        </p>
      )}
      {!api.isSample && !id && result === null && (
        <p className="mt-3 text-sm text-stone-600" data-testid="counter-no-id">
          This draft has no negotiation id yet, so it cannot be approved from here.
        </p>
      )}

      {result && (
        <p
          className={`mt-3 rounded-md px-3 py-2 text-sm ${result.sent ? "bg-green-50 text-green-900" : "bg-amber-50 text-amber-900"}`}
          data-testid="counter-result"
          role="status"
        >
          {result.sent ? `Approved and sent to ${to}.` : "Approved, but the message was not sent. Try again later."}
        </p>
      )}
      {error && (
        <p className="mt-3 rounded-md bg-red-50 px-3 py-2 text-sm text-red-800" role="alert" data-testid="counter-error">
          {error}
        </p>
      )}

      {!confirming ? (
        <button
          type="button"
          onClick={() => setConfirming(true)}
          disabled={!canApprove}
          className="mt-3 rounded-md bg-amber-700 px-4 py-2 text-sm font-medium text-white disabled:cursor-not-allowed disabled:bg-stone-300"
          data-testid="counter-approve"
        >
          Approve and send
        </button>
      ) : (
        <div className="mt-3 rounded-md border border-amber-300 bg-amber-50 p-3" data-testid="counter-confirm">
          <p className="mb-2 text-sm">
            This sends the message above to {to}. It cannot be taken back.
          </p>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={approve}
              disabled={busy}
              className="rounded-md bg-amber-700 px-4 py-2 text-sm font-medium text-white disabled:bg-stone-300"
              data-testid="counter-confirm-yes"
            >
              {busy ? "Sending…" : "Yes, send it"}
            </button>
            <button
              type="button"
              onClick={() => setConfirming(false)}
              disabled={busy}
              className="rounded-md border border-stone-300 px-4 py-2 text-sm"
            >
              Cancel
            </button>
          </div>
        </div>
      )}
    </section>
  );
}
