import { getApi } from "@/lib/api/client";

/** Shown on every page while the app reads fixtures instead of the live API. */
export function SampleBanner() {
  if (!getApi().isSample) return null;
  return (
    <div data-testid="sample-banner" className="bg-amber-400 px-4 py-1.5 text-center text-xs font-semibold tracking-wide text-stone-900">
      SAMPLE DATA — these are example plans from the repo fixtures, not a real project. Set NEXT_PUBLIC_API_URL to use the live API.
    </div>
  );
}
