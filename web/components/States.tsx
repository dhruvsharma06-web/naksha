import type { ReactNode } from "react";
import { ApiError } from "@/lib/api/client";
import { userMessage } from "@/lib/ui/safe";

export function Loading({ what = "Loading" }: { what?: string }) {
  return (
    <div role="status" className="flex items-center gap-2 p-6 text-stone-500">
      <span className="h-3 w-3 animate-pulse rounded-full bg-amber-500" /> {what}…
    </div>
  );
}

export function ErrorBox({ error, onRetry }: { error: Error; onRetry?: () => void }) {
  const api = error instanceof ApiError ? error : null;
  return (
    <div role="alert" data-testid="error" className="m-4 rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800">
      <p className="font-medium">{api?.code === "sample_mode" ? "Not available in sample mode" : "Something went wrong"}</p>
      <p className="mt-1">{userMessage(error)}</p>
      {onRetry && (api?.retryable ?? true) && (
        <button onClick={onRetry} className="mt-3 rounded-md bg-red-700 px-3 py-1.5 text-white hover:bg-red-800">
          Retry
        </button>
      )}
    </div>
  );
}

export function Empty({ children }: { children: ReactNode }) {
  return <div className="m-4 rounded-lg border border-dashed border-stone-300 p-6 text-center text-stone-500">{children}</div>;
}
