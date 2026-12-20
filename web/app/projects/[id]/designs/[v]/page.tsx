"use client";

import dynamic from "next/dynamic";
import { useParams } from "next/navigation";
import { useMemo, useState } from "react";
import { ChangeRequest } from "@/components/design/ChangeRequest";
import { ElementDetails } from "@/components/design/ElementDetails";
import { ElementIssues } from "@/components/design/ElementIssues";
import { FindingsPanel } from "@/components/design/FindingsPanel";
import { PlanView2D } from "@/components/PlanView2D";
import { ProjectTabs } from "@/components/ProjectTabs";
import { Empty, ErrorBox, Loading } from "@/components/States";
import { getApi, saveDesignModel } from "@/lib/api/client";
import { floorStats, indexElements } from "@/lib/plan/geometry";
import { glbFileName } from "@/lib/plan/glb";
import { openDeviationMarks, unplacedDeviations } from "@/lib/ui/deviations";
import { useAsync } from "@/lib/ui/useAsync";

// three.js needs the browser; load the 3D view only on the client.
const House3D = dynamic(() => import("@/components/House3D"), { ssr: false, loading: () => <Loading what="Loading 3D" /> });

export default function DesignPage() {
  const params = useParams<{ id: string; v: string }>();
  // A new key per design resets floor, selection and finding when the URL changes.
  return <DesignView key={`${params.id}/${params.v}`} projectId={params.id} versionText={params.v} />;
}

function DesignView({ projectId, versionText }: { projectId: string; versionText: string }) {
  const version = Number(versionText);
  const validVersion = Number.isInteger(version) && version >= 1;
  const state = useAsync(
    () => (validVersion ? getApi().getDesign(projectId, version) : Promise.reject(new Error("The design version must be a whole number from 1."))),
    `${projectId}/${versionText}`,
  );
  // A deviation load failure stays inside devState: the design still works.
  const devState = useAsync(() => getApi().listDeviations(projectId), `${projectId}/deviations`);
  const devs = useMemo(() => (devState.status === "ready" ? devState.data : []), [devState]);
  const marks = useMemo(() => openDeviationMarks(devs), [devs]);
  const flagged = useMemo(() => new Set(marks.keys()), [marks]);
  const [view, setView] = useState<"2d" | "3d">("2d");
  const [level, setLevel] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [finding, setFinding] = useState<number | null>(null);

  const design = state.status === "ready" ? state.data : null;
  const highlight = useMemo(
    () => new Set(design && finding !== null ? design.findings[finding]?.element_ids ?? [] : []),
    [design, finding],
  );

  return (
    <div>
      <ProjectTabs projectId={projectId} />
      <h1 className="mb-2 text-xl font-semibold">Design, version {version}</h1>
      {state.status === "loading" && <Loading what="Loading design" />}
      {state.status === "error" && <ErrorBox error={state.error} onRetry={state.reload} />}
      {design && design.plan_json.floors.length === 0 && <Empty>This design has no floors yet.</Empty>}
      {design && design.plan_json.floors.length > 0 && (() => {
        const floors = [...design.plan_json.floors].sort((a, b) => a.level - b.level);
        const floor = floors.find((f) => f.level === level) ?? floors[0];
        const stats = floorStats(floor);
        const index = indexElements(design.plan_json);
        const placed = [...marks.keys()].filter((id) => index.has(id)).length;
        const unplaced = unplacedDeviations(devs, design.plan_json).length;
        return (
          <div className="grid gap-4 lg:grid-cols-[1fr_320px]">
            <section className="min-w-0">
              <div className="mb-2 flex flex-wrap items-center gap-2">
                <div className="inline-flex rounded-md border border-stone-300 bg-white p-0.5 text-sm" role="tablist">
                  {(["2d", "3d"] as const).map((v) => (
                    <button key={v} role="tab" aria-selected={view === v} onClick={() => setView(v)} className={`rounded px-3 py-1 ${view === v ? "bg-stone-800 text-white" : ""}`}>
                      {v.toUpperCase()}
                    </button>
                  ))}
                </div>
                <div className="inline-flex rounded-md border border-stone-300 bg-white p-0.5 text-sm">
                  {floors.map((f) => (
                    <button key={f.level} onClick={() => setLevel(f.level)} className={`rounded px-3 py-1 ${floor.level === f.level ? "bg-amber-700 text-white" : ""}`}>
                      {f.level === 0 ? "Ground" : `Floor ${f.level}`}
                    </button>
                  ))}
                </div>
                <span className="text-xs text-stone-500">Version {version}</span>
              </div>
              <div className="overflow-hidden rounded-lg border border-stone-200 bg-white">
                {view === "2d" ? (
                  <PlanView2D floor={floor} highlight={highlight} marks={marks} selected={selected} onSelect={setSelected} className="h-[60vh] w-full" />
                ) : (
                  <House3D plan={design.plan_json} upToLevel={floor.level} highlight={new Set([...highlight, ...(selected ? [selected] : [])])} flagged={flagged} exportName={glbFileName(projectId, version, floor.level)} onSaveModel={getApi().isSample ? undefined : (model) => saveDesignModel(getApi(), projectId, version, model).then(() => undefined)} onSelect={setSelected} className="h-[60vh] w-full" />
                )}
              </div>
              {placed > 0 && (
                <p className="mt-2 text-xs text-stone-600" data-testid="deviation-legend">
                  Orange marker: open site deviation. Open site deviations: {placed}
                </p>
              )}
              {unplaced > 0 && (
                <p className="mt-1 text-xs text-amber-800" data-testid="unplaced-deviations">
                  {unplaced} site {unplaced === 1 ? "deviation points" : "deviations point"} at an element not in this design.
                </p>
              )}
              <dl className="mt-3 grid grid-cols-3 gap-2 text-center text-sm sm:grid-cols-6" data-testid="floor-stats">
                {[
                  ["Rooms", stats.rooms],
                  ["Room area (centre-line)", `${stats.roomAreaM2.toFixed(1)} m²`],
                  ["Walls", `${stats.wallLengthM.toFixed(1)} m`],
                  ["Doors", stats.doors],
                  ["Windows", stats.windows],
                  ["Columns", stats.columns],
                ].map(([k, v]) => (
                  <div key={String(k)} className="rounded-md bg-white p-2 shadow-sm">
                    <dt className="text-xs text-stone-500">{k}</dt>
                    <dd className="font-semibold">{v}</dd>
                  </div>
                ))}
              </dl>
            </section>
            <aside className="space-y-4">
              <div>
                <label htmlFor="element-picker" className="mb-1 block text-sm font-medium">
                  Choose an element
                </label>
                <select
                  id="element-picker"
                  value={selected && index.get(selected)?.level === floor.level ? selected : ""}
                  onChange={(e) => setSelected(e.target.value || null)}
                  className="w-full rounded-md border border-stone-300 bg-white px-2 py-1.5 text-sm"
                  data-testid="element-picker"
                >
                  <option value="">None</option>
                  <optgroup label="Rooms">
                    {floor.rooms.map((r) => <option key={r.id} value={r.id}>{`${r.type.replace(/_/g, " ")} (${r.id})`}</option>)}
                  </optgroup>
                  <optgroup label="Doors and windows">
                    {floor.openings.map((o) => <option key={o.id} value={o.id}>{`${o.type} (${o.id})`}</option>)}
                  </optgroup>
                  <optgroup label="Walls">
                    {floor.walls.map((w) => <option key={w.id} value={w.id}>{`wall (${w.id})`}</option>)}
                  </optgroup>
                  {floor.columns.length > 0 && (
                    <optgroup label="Columns">
                      {floor.columns.map((c) => <option key={c.id} value={c.id}>{`column (${c.id})`}</option>)}
                    </optgroup>
                  )}
                </select>
              </div>
              {selected ? (
                <>
                  <ElementDetails plan={design.plan_json} id={selected} />
                  <ElementIssues elementId={selected} findings={design.findings} deviations={devState} onPickFinding={(i) => setFinding(i)} />
                </>
              ) : (
                <p className="text-sm text-stone-500">Tap a room, wall, door or window, or choose one above, to see its exact measurements.</p>
              )}
              <div>
                <FindingsPanel findings={design.findings} active={finding} onPick={(i) => {
                  setFinding(i);
                  const first = i === null ? undefined : design.findings[i]?.element_ids[0];
                  // jump to the floor of the first element the finding points at
                  const ref = first ? indexElements(design.plan_json).get(first) : undefined;
                  if (ref) setLevel(ref.level);
                }} />
              </div>
              <ChangeRequest projectId={projectId} version={version} />
            </aside>
          </div>
        );
      })()}
    </div>
  );
}
