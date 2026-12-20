"use client";

import { useRouter } from "next/navigation";
import { useEffect, useId, useRef, useState } from "react";
import { getApi, waitForJob } from "@/lib/api/client";
import { CHANGE_TEXT_MAX, checkChangeText, jobStatusLabel, newVersionFrom } from "@/lib/ui/changes";

/**
 * "Ask for a change": sends the request to POST /projects/{id}/designs/{v}/edit, waits for the
 * job and opens the new version. Versions never change in place, so the current one stays as is.
 * In sample mode nothing is sent and the button says why.
 */
export function ChangeRequest({ projectId, version }: { projectId: string; version: number }) {
  const router = useRouter();
  const inputId = useId();
  const api = getApi();
  const [text, setText] = useState("");
  const [touched, setTouched] = useState(false);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);

  // Stop polling if the person leaves the page while the job runs.
  useEffect(() => () => abort.current?.abort(), []);

  const check = checkChangeText(text);
  const busy = status !== null;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!check.ok || busy || api.isSample) return;
    setError(null);
    setNotice(null);
    const controller = new AbortController();
    abort.current = controller;
    try {
      setStatus("Sending");
      const { job_id } = await api.editDesign(projectId, version, check.text);
      const result = await waitForJob(api, job_id, {
        signal: controller.signal,
        onStatus: (s) => setStatus(jobStatusLabel(s.status)),
      });
      const next = newVersionFrom(result);
      if (next === null) {
        setNotice("The change is made, but the job did not say which version it created, so this page cannot open it.");
        setStatus(null);
        return;
      }
      router.push(`/projects/${encodeURIComponent(projectId)}/designs/${next}`);
    } catch (err) {
      if (controller.signal.aborted) return;
      setError(err instanceof Error ? err.message : String(err));
      setStatus(null);
    }
  }

  return (
    <form onSubmit={submit} noValidate className="rounded-lg border border-stone-200 bg-white p-3" data-testid="change-request">
      <label htmlFor={inputId} className="mb-1 block font-semibold">
        Ask for a change
      </label>
      <p className="mb-2 text-xs text-stone-500">
        Say what to change, for example &ldquo;make the kitchen 1 m wider&rdquo;. You get a new version; version {version} stays as it is.
      </p>
      <textarea
        id={inputId}
        value={text}
        onChange={(e) => setText(e.target.value)}
        maxLength={CHANGE_TEXT_MAX}
        rows={3}
        disabled={api.isSample || busy}
        className="w-full rounded-md border border-stone-300 px-3 py-2 text-sm disabled:bg-stone-50"
        data-testid="change-text"
      />
      <div className="mt-1 flex items-center justify-between gap-2">
        <span className="text-xs text-stone-500">
          {text.trim().length} / {CHANGE_TEXT_MAX}
        </span>
        <button
          type="submit"
          disabled={api.isSample || busy}
          className="rounded-md bg-stone-800 px-3 py-1.5 text-sm text-white disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy ? "Working…" : "Make new version"}
        </button>
      </div>
      {api.isSample && (
        <p className="mt-2 text-xs text-stone-600" data-testid="change-sample-note">
          Changes need the live API. In sample mode the design cannot get a new version.
        </p>
      )}
      {touched && !check.ok && !api.isSample && (
        <p className="mt-2 text-xs text-red-700" role="alert">
          {check.message}
        </p>
      )}
      {status && (
        <p role="status" className="mt-2 text-sm text-stone-600" data-testid="change-status">
          {status}…
        </p>
      )}
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-800" data-testid="change-error">
          {error}
        </p>
      )}
      {notice && (
        <p className="mt-2 text-sm text-amber-800" data-testid="change-notice">
          {notice}
        </p>
      )}
    </form>
  );
}
