"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { ErrorBox } from "@/components/States";
import { FACINGS, getApi, waitForJob, type Facing, type JobStatus } from "@/lib/api/client";
import { BRIEF_MAX_CHARS, checkBrief, checkPlot, feetToMetres, rectanglePlot } from "@/lib/ui/forms";

type Unit = "m" | "ft";

export default function NewProjectPage() {
  const router = useRouter();
  const [brief, setBrief] = useState("");
  const [unit, setUnit] = useState<Unit>("ft");
  const [width, setWidth] = useState("30");
  const [depth, setDepth] = useState("40");
  const [facing, setFacing] = useState<Facing>("E");
  const [roads, setRoads] = useState<Facing[]>(["E"]);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [touched, setTouched] = useState(false);

  const toM = (v: string) => (unit === "ft" ? feetToMetres(Number(v)) : Number(v));
  const plot = { widthM: toM(width), depthM: toM(depth), facing, roadSides: roads };
  const plotErrors = checkPlot(plot);
  const briefError = checkBrief(brief);
  const valid = !briefError && Object.keys(plotErrors).length === 0;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setTouched(true);
    if (!valid) return;
    setError(null);
    try {
      const api = getApi();
      setStatus("Creating project");
      const { project_id } = await api.createProject();
      setStatus("Saving plot");
      await api.savePlot(project_id, rectanglePlot(plot));
      setStatus("Designing your home");
      const { job_id } = await api.submitBrief(project_id, brief.trim());
      await waitForJob(api, job_id, { onStatus: (s: JobStatus) => setStatus(s.status === "queued" ? "Waiting in queue" : "Designing your home") });
      router.push(`/projects/${encodeURIComponent(project_id)}/designs/1`);
    } catch (err) {
      setError(err instanceof Error ? err : new Error(String(err)));
      setStatus(null);
    }
  }

  const field = "mt-1 w-full rounded-md border border-stone-300 bg-white px-3 py-2 text-sm";
  const hint = (msg?: string) => (touched && msg ? <p className="mt-1 text-xs text-red-700">{msg}</p> : null);

  return (
    <form onSubmit={submit} className="mx-auto max-w-2xl space-y-6" noValidate>
      <div>
        <h1 className="text-xl font-semibold">New project</h1>
        <p className="text-sm text-stone-500">Tell us about the plot and the home you want. You can fine-tune every measurement after the first design.</p>
      </div>

      <fieldset className="space-y-3 rounded-lg border border-stone-200 bg-white p-4">
        <legend className="px-1 font-medium">Plot</legend>
        <div className="flex gap-2 text-sm" role="radiogroup" aria-label="Units">
          {(["ft", "m"] as const).map((u) => (
            <label key={u} className="flex items-center gap-1">
              <input type="radio" name="unit" checked={unit === u} onChange={() => setUnit(u)} /> {u === "ft" ? "feet" : "metres"}
            </label>
          ))}
        </div>
        <div className="grid grid-cols-2 gap-3">
          <label className="text-sm">Width (front)
            <input inputMode="decimal" className={field} value={width} onChange={(e) => setWidth(e.target.value)} aria-invalid={touched && !!plotErrors.widthM} />
            {hint(plotErrors.widthM)}
          </label>
          <label className="text-sm">Depth
            <input inputMode="decimal" className={field} value={depth} onChange={(e) => setDepth(e.target.value)} aria-invalid={touched && !!plotErrors.depthM} />
            {hint(plotErrors.depthM)}
          </label>
        </div>
        {unit === "ft" && Number.isFinite(plot.widthM) && Number.isFinite(plot.depthM) && (
          <p className="text-xs text-stone-500">= {plot.widthM.toFixed(2)} × {plot.depthM.toFixed(2)} m</p>
        )}
        <label className="block text-sm">Facing (the side the main door looks to)
          <select className={field} value={facing} onChange={(e) => setFacing(e.target.value as Facing)}>
            {FACINGS.map((f) => <option key={f}>{f}</option>)}
          </select>
        </label>
        <div className="text-sm">
          <p>Road on which sides?</p>
          <div className="mt-1 flex flex-wrap gap-3">
            {(["N", "E", "S", "W"] as const).map((s) => (
              <label key={s} className="flex items-center gap-1">
                <input type="checkbox" checked={roads.includes(s)} onChange={(e) => setRoads(e.target.checked ? [...roads, s] : roads.filter((r) => r !== s))} /> {s}
              </label>
            ))}
          </div>
          {hint(plotErrors.roadSides)}
        </div>
      </fieldset>

      <fieldset className="rounded-lg border border-stone-200 bg-white p-4">
        <legend className="px-1 font-medium">Your brief</legend>
        <textarea
          aria-label="Your brief"
          className={`${field} h-36`}
          maxLength={BRIEF_MAX_CHARS}
          placeholder="e.g. G+1 house, 3 bedrooms with attached toilets, puja room in the north-east, open kitchen, parking for one car"
          value={brief}
          onChange={(e) => setBrief(e.target.value)}
          aria-invalid={touched && !!briefError}
        />
        <div className="flex justify-between text-xs text-stone-500">
          <span>{hint(briefError)}</span>
          <span>{brief.length}/{BRIEF_MAX_CHARS}</span>
        </div>
      </fieldset>

      {error && <ErrorBox error={error} />}
      <button type="submit" disabled={status !== null} className="w-full rounded-md bg-amber-700 px-4 py-2.5 font-medium text-white hover:bg-amber-800 disabled:opacity-60 sm:w-auto">
        {status ? `${status}…` : "Generate design"}
      </button>
    </form>
  );
}
