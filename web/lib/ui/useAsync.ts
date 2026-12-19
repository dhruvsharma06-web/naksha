"use client";

import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api/client";

export type AsyncState<T> =
  | { status: "loading" }
  | { status: "error"; error: ApiError | Error }
  | { status: "ready"; data: T };

type Settled<T> = { key: string } & ({ status: "error"; error: Error } | { status: "ready"; data: T });

/**
 * Runs `load` when `key` changes; `reload` runs it again (for a Retry button).
 * The result is stored with the request it belongs to, so a stale answer is never shown and
 * "loading" is derived instead of being set inside the effect.
 */
export function useAsync<T>(load: () => Promise<T>, key: string): AsyncState<T> & { reload: () => void } {
  const [nonce, setNonce] = useState(0);
  const [settled, setSettled] = useState<Settled<T> | null>(null);
  const reload = useCallback(() => setNonce((n) => n + 1), []);
  const requestKey = `${key}#${nonce}`;

  useEffect(() => {
    let live = true;
    load().then(
      (data) => live && setSettled({ key: requestKey, status: "ready", data }),
      (error: unknown) =>
        live && setSettled({ key: requestKey, status: "error", error: error instanceof Error ? error : new Error(String(error)) }),
    );
    return () => {
      live = false;
    };
    // `load` is recreated every render; `requestKey` says when the request really changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [requestKey]);

  if (!settled || settled.key !== requestKey) return { status: "loading", reload };
  return settled.status === "ready"
    ? { status: "ready", data: settled.data, reload }
    : { status: "error", error: settled.error, reload };
}
