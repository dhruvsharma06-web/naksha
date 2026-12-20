"use client";

import { useState } from "react";
import { FilePick } from "@/components/studio/FilePick";
import { getApi, uploadToPresignedUrl } from "@/lib/api/client";
import { userMessage } from "@/lib/ui/safe";

type Step = { kind: "idle" } | { kind: "busy"; what: string } | { kind: "done"; photoId: string } | { kind: "error"; message: string };

/**
 * Sends one site photo: POST /projects/{id}/photos gives a presigned S3 URL and a photo id, then
 * the browser PUTs the file to that URL. Site Watch compares the photo with the design later, so
 * deviations appear in the list some time after the upload. In sample mode nothing is sent.
 */
export function SitePhotoUpload({ projectId, onUploaded }: { projectId: string; onUploaded?: () => void }) {
  const api = getApi();
  const [file, setFile] = useState<File | null>(null);
  const [step, setStep] = useState<Step>({ kind: "idle" });
  // A new picker after each upload clears the previous preview.
  const [pickerKey, setPickerKey] = useState(0);
  const busy = step.kind === "busy";

  async function upload() {
    if (!file || busy || api.isSample) return;
    try {
      setStep({ kind: "busy", what: "Getting an upload address" });
      const { upload_url, photo_id } = await api.createPhotoUpload(projectId);
      setStep({ kind: "busy", what: "Uploading the photo" });
      await uploadToPresignedUrl(upload_url, file);
      setStep({ kind: "done", photoId: photo_id });
      setFile(null);
      setPickerKey((k) => k + 1);
      onUploaded?.();
    } catch (err) {
      setStep({ kind: "error", message: userMessage(err) });
    }
  }

  return (
    <section className="mb-4 rounded-lg border border-stone-200 bg-white p-3" data-testid="site-photo">
      <h2 className="mb-2 font-semibold">Add a site photo</h2>
      <FilePick
        key={pickerKey}
        purpose="site_photo"
        label="Photo of the work on site (JPEG, PNG or WebP, up to 15 MB)"
        testId="site-photo-pick"
        onFile={(f) => {
          setFile(f);
          if (step.kind !== "busy") setStep({ kind: "idle" });
        }}
        note={api.isSample ? "stays in this browser" : "sent only when you press Upload"}
        showSendSize={false}
      />
      <div className="mt-3 flex items-center gap-3">
        <button
          type="button"
          onClick={upload}
          disabled={!file || busy || api.isSample}
          className="rounded-md bg-stone-800 px-3 py-1.5 text-sm text-white disabled:cursor-not-allowed disabled:opacity-50"
        >
          {busy ? "Uploading…" : "Upload"}
        </button>
        {busy && (
          <span role="status" className="text-sm text-stone-600">
            {step.what}…
          </span>
        )}
      </div>
      {api.isSample && (
        <p className="mt-2 text-xs text-stone-600" data-testid="site-photo-sample-note">
          Uploading needs the live API. In sample mode you can preview a photo, but it is not sent.
        </p>
      )}
      {step.kind === "done" && (
        <p className="mt-2 text-sm text-green-800" data-testid="site-photo-done">
          Uploaded as photo {step.photoId}. Site Watch compares it with the design, and any deviations it finds show in the list below.
        </p>
      )}
      {step.kind === "error" && (
        <p role="alert" className="mt-2 text-sm text-red-800" data-testid="site-photo-error">
          {step.message}
        </p>
      )}
    </section>
  );
}
