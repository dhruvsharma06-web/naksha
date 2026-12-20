"use client";

import { useEffect, useId, useRef, useState } from "react";
import { checkSignature, SNIFF_BYTES } from "@/lib/ui/safe";
import { checkUpload, formatBytes, resizeTarget, UPLOAD_RULES, type UploadPurpose } from "@/lib/ui/studio";

interface Picked {
  name: string;
  size: number;
  kind: "image" | "pdf";
  url: string;
}

/**
 * Picks a photo or drawing and previews it in this browser. FilePick itself never uploads:
 * a screen that may send the file gets it through `onFile` and says so in `note`.
 */
export function FilePick({
  purpose,
  label,
  testId,
  onPicked,
  onFile,
  note = "stays in this browser",
  showSendSize = true,
}: {
  purpose: UploadPurpose;
  label: string;
  testId: string;
  onPicked?: (picked: boolean) => void;
  /** The checked file, or null when a pick was refused. */
  onFile?: (file: File | null) => void;
  /** Ends the caption, e.g. where the file goes. */
  note?: string;
  /** Show the size the image would be resized to for the vision model. */
  showSendSize?: boolean;
}) {
  const inputId = useId();
  const [picked, setPicked] = useState<Picked | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [size, setSize] = useState<{ w: number; h: number } | null>(null);
  const pickSeq = useRef(0);

  // The preview URL is made when a file is picked and released when it is replaced or the panel closes.
  useEffect(() => {
    if (!picked) return;
    return () => URL.revokeObjectURL(picked.url);
  }, [picked]);

  function refuse(message: string) {
    setPicked(null);
    setError(message);
    onPicked?.(false);
    onFile?.(null);
  }

  async function pick(file: File | undefined): Promise<void> {
    setSize(null);
    if (!file) return;
    const seq = ++pickSeq.current;
    const check = checkUpload(purpose, file);
    if (!check.ok) {
      refuse(check.message);
      return;
    }
    // The browser sets File.type from the extension, so also check the real first bytes.
    let head: Uint8Array;
    try {
      head = new Uint8Array(await file.slice(0, SNIFF_BYTES).arrayBuffer());
    } catch {
      if (seq === pickSeq.current) refuse("Could not read the file.");
      return;
    }
    if (seq !== pickSeq.current) return; // a newer pick won
    const sig = checkSignature(file.type, head);
    if (!sig.ok) {
      refuse(sig.message);
      return;
    }
    setError(null);
    setPicked({ name: file.name, size: file.size, kind: check.kind, url: URL.createObjectURL(file) });
    onPicked?.(true);
    onFile?.(file);
  }

  const target = size ? resizeTarget(size.w, size.h) : null;

  return (
    <div data-testid={testId}>
      <label htmlFor={inputId} className="mb-1 block text-sm font-medium">
        {label}
      </label>
      <input
        id={inputId}
        type="file"
        accept={UPLOAD_RULES[purpose].accept}
        className="block w-full text-sm text-stone-600 file:mr-3 file:rounded-md file:border file:border-stone-300 file:bg-white file:px-3 file:py-1.5 file:text-sm file:text-stone-800 hover:file:bg-stone-50"
        onChange={(e) => {
          void pick(e.target.files?.[0]);
          e.target.value = ""; // so picking the same file again still fires
        }}
      />
      {error && (
        <p role="alert" className="mt-2 text-sm text-red-800" data-testid={`${testId}-error`}>
          {error}
        </p>
      )}
      {picked && (
        <figure className="mt-3">
          {picked.kind === "image" ? (
            // A local blob preview; next/image cannot optimise blob: URLs.
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={picked.url}
              alt={`Preview of ${picked.name}`}
              className="max-h-72 w-full rounded-md border border-stone-200 bg-stone-50 object-contain"
              onLoad={(e) => setSize({ w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
              data-testid={`${testId}-preview`}
            />
          ) : (
            <object
              data={picked.url}
              type="application/pdf"
              aria-label={`Preview of ${picked.name}`}
              className="h-72 w-full rounded-md border border-stone-200 bg-stone-50"
              data-testid={`${testId}-preview`}
            >
              <p className="p-4 text-sm text-stone-500">This browser cannot show the PDF here; it is still picked.</p>
            </object>
          )}
          <figcaption className="mt-1 text-xs text-stone-500" data-testid={`${testId}-caption`}>
            {picked.name} · {formatBytes(picked.size)}
            {size && target && (
              <>
                {" "}· {size.w} × {size.h} px
                {showSendSize && (target.width !== size.w || target.height !== size.h) && `, would be sent as ${target.width} × ${target.height} px`}
              </>
            )}
            {" "}· {note}
          </figcaption>
        </figure>
      )}
    </div>
  );
}
