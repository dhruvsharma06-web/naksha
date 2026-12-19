"use client";

import { useParams } from "next/navigation";
import { ProjectTabs } from "@/components/ProjectTabs";
import { SitePhotoUpload } from "@/components/site/SitePhotoUpload";
import { Empty, ErrorBox, Loading } from "@/components/States";
import { getApi } from "@/lib/api/client";
import { DEVIATION_SEVERITY } from "@/lib/ui/deviations";
import { useAsync } from "@/lib/ui/useAsync";

export default function DeviationsPage() {
  const { id } = useParams<{ id: string }>();
  const state = useAsync(() => getApi().listDeviations(id), id);
  return (
    <div>
      <ProjectTabs projectId={id} />
      <h1 className="mb-1 text-xl font-semibold">Site deviations</h1>
      <p className="mb-4 text-sm text-stone-500">Differences between site photos and the design.</p>
      <SitePhotoUpload projectId={id} onUploaded={state.reload} />
      {state.status === "loading" && <Loading what="Loading deviations" />}
      {state.status === "error" && <ErrorBox error={state.error} onRetry={state.reload} />}
      {state.status === "ready" && state.data.length === 0 && <Empty>No deviations reported.</Empty>}
      {state.status === "ready" && state.data.length > 0 && (
        <ul className="space-y-2">
          {state.data.map((d, i) => (
            <li key={`${d.photo_id}-${d.element_id}-${i}`} className="rounded-md border border-stone-200 bg-white p-3 text-sm">
              <span className={`rounded px-1.5 py-0.5 text-xs font-semibold ${DEVIATION_SEVERITY[d.severity].style}`}>{DEVIATION_SEVERITY[d.severity].label}</span>
              <span className="ml-2 text-xs text-stone-500">{d.status}</span>
              <p className="mt-1">Element <code>{d.element_id}</code> is off by {d.offset_cm.toFixed(0)} cm (photo {d.photo_id}).</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
