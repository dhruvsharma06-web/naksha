"use client";

import Link from "next/link";
import { useParams } from "next/navigation";
import { useId, useState, type ReactNode } from "react";
import { ProjectTabs } from "@/components/ProjectTabs";
import { FilePick } from "@/components/studio/FilePick";
import { getApi } from "@/lib/api/client";
import { useAsync } from "@/lib/ui/useAsync";
import {
  STUDIO_NOTES_MAX,
  STUDIO_STYLES,
  WAITS_ON,
  normaliseHex,
  roomChoices,
  styleLabel,
  type StudioFeature,
  type StudioStyle,
} from "@/lib/ui/studio";

const field = "mt-0.5 w-full rounded border border-stone-300 bg-white px-2 py-1 text-sm text-stone-900";

/** One Studio action. Its button stays off until the endpoint exists, and says what it waits on. */
function FeatureCard({ feature, title, what, children }: { feature: StudioFeature; title: string; what: string; children: ReactNode }) {
  const waitsId = useId();
  return (
    <section className="flex flex-col rounded-lg border border-stone-200 bg-white p-4" data-testid={`studio-${feature}`}>
      <h2 className="font-medium">{title}</h2>
      <p className="mb-3 text-sm text-stone-500">{what}</p>
      <div className="flex-1 space-y-2">{children}</div>
      <button
        type="button"
        disabled
        aria-describedby={waitsId}
        className="mt-4 rounded-md bg-amber-700 px-3 py-1.5 text-sm font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
      >
        Generate
      </button>
      <p id={waitsId} className="mt-1 text-xs text-stone-500" data-testid={`waits-${feature}`}>
        {WAITS_ON[feature]}
      </p>
    </section>
  );
}

function StyleSelect({ value, onChange, testId }: { value: StudioStyle; onChange: (s: StudioStyle) => void; testId: string }) {
  return (
    <label className="block text-xs text-stone-500">
      Style
      <select className={field} value={value} onChange={(e) => onChange(e.target.value as StudioStyle)} data-testid={testId}>
        {STUDIO_STYLES.map((s) => (
          <option key={s} value={s}>
            {styleLabel(s)}
          </option>
        ))}
      </select>
    </label>
  );
}

function Notes({ label, value, onChange }: { label: string; value: string; onChange: (v: string) => void }) {
  return (
    <label className="block text-xs text-stone-500">
      {label}
      <textarea className={field} rows={2} maxLength={STUDIO_NOTES_MAX} value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  );
}

export default function StudioPage() {
  const { id } = useParams<{ id: string }>();
  const design = useAsync(() => getApi().getDesign(id, 1), id);
  const rooms = design.status === "ready" ? roomChoices(design.data.plan_json) : [];

  const [restyle, setRestyle] = useState<{ style: StudioStyle; notes: string }>({ style: "contemporary_indian", notes: "" });
  const [hexText, setHexText] = useState("#E8DCC4");
  const hex = normaliseHex(hexText);
  const [palette, setPalette] = useState({ room: "", preferences: "" });
  const [exterior, setExterior] = useState<{ style: StudioStyle; notes: string }>({ style: "modern", notes: "" });

  return (
    <div>
      <ProjectTabs projectId={id} />
      <h1 className="mb-2 text-xl font-semibold">Design Studio</h1>
      <p className="mb-4 rounded-md border border-sky-200 bg-sky-50 p-3 text-sm text-sky-900" data-testid="studio-preview-note">
        Preview of a planned feature. Nothing on this page is sent anywhere yet: the photo stays in this browser and
        each Generate button says what it waits on. Generated images will be labelled as generated, never shown as
        photos of your room.
      </p>

      <div className="mb-6 grid gap-4 md:grid-cols-2">
        <div className="rounded-lg border border-stone-200 bg-white p-4">
          <FilePick purpose="room_photo" label="Room photo (for restyle, recolour and palette)" testId="room-photo" />
        </div>
        <div className="rounded-lg border border-stone-200 bg-white p-4 text-sm">
          <label className="block text-xs text-stone-500">
            Room in this design (optional, used for the palette)
            <select className={field} value={palette.room} onChange={(e) => setPalette({ ...palette, room: e.target.value })} data-testid="studio-room">
              <option value="">No room</option>
              {rooms.map((r) => (
                <option key={r.id} value={r.id}>
                  {r.label}
                </option>
              ))}
            </select>
          </label>
          {design.status === "error" && (
            <p className="mt-2 text-xs text-stone-500" data-testid="studio-room-error">
              Rooms are not available: {design.error.message}
            </p>
          )}
          <p className="mt-3 text-xs text-stone-500">
            Linking a room lets the palette use its direction and type. Colour advice cites a source only when one
            supports it; no source in Naksha covers colours yet, so reasons will be visual.
          </p>
        </div>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <FeatureCard feature="restyle" title="Restyle the room" what="See the same room, same layout, in another style.">
          <StyleSelect value={restyle.style} onChange={(style) => setRestyle({ ...restyle, style })} testId="restyle-style" />
          <Notes label="Notes (optional)" value={restyle.notes} onChange={(notes) => setRestyle({ ...restyle, notes })} />
        </FeatureCard>

        <FeatureCard feature="recolour" title="Recolour the walls" what="Repaint only the walls in your photo.">
          <div className="flex items-end gap-2">
            <label className="block text-xs text-stone-500">
              Pick
              <input
                type="color"
                className="mt-0.5 block h-8 w-12 cursor-pointer rounded border border-stone-300"
                value={(hex ?? "#E8DCC4").toLowerCase()}
                onChange={(e) => setHexText(e.target.value.toUpperCase())}
                data-testid="recolour-picker"
              />
            </label>
            <label className="block flex-1 text-xs text-stone-500">
              Hex
              <input className={field} value={hexText} onChange={(e) => setHexText(e.target.value)} data-testid="recolour-hex" />
            </label>
            <span
              aria-hidden
              className="mb-0.5 h-8 w-8 rounded border border-stone-300"
              style={{ background: hex ?? "transparent" }}
              data-testid="recolour-swatch"
            />
          </div>
          {hex ? (
            <p className="text-xs text-stone-500">The generated photo shows an approximate colour; the swatch is the exact one.</p>
          ) : (
            <p role="alert" className="text-xs text-red-800" data-testid="recolour-error">
              Enter a colour like #E8DCC4.
            </p>
          )}
        </FeatureCard>

        <FeatureCard feature="palette" title="Which colours suit this room" what="4 to 6 colours, each with a reason.">
          <Notes label="What you like (optional)" value={palette.preferences} onChange={(preferences) => setPalette({ ...palette, preferences })} />
        </FeatureCard>

        <FeatureCard feature="exterior" title="Exterior render" what="A rendered look for the outside that keeps your house's real shape.">
          <StyleSelect value={exterior.style} onChange={(style) => setExterior({ ...exterior, style })} testId="exterior-style" />
          <Notes label="Notes (optional)" value={exterior.notes} onChange={(notes) => setExterior({ ...exterior, notes })} />
          <p className="text-xs text-stone-500">
            Starts from a still of the{" "}
            <Link className="text-amber-700 hover:underline" href={`/projects/${encodeURIComponent(id)}/designs/1`}>
              3D view of design 1
            </Link>
            .
          </p>
        </FeatureCard>
      </div>
    </div>
  );
}
