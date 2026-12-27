import { useEffect, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import type { ThreadkeepClient } from "./api";

// The stream is a wake-up channel. Refetch authoritative state from the database.
// Each effect owns its own cursor, abort controller, timer and cache key.
export function useUpdates(
  client: ThreadkeepClient,
  kind: "jobs" | "conversations",
  id: string | undefined,
  initialCursor: number,
) {
  const cache = useQueryClient();
  const [status, setStatus] = useState<"live" | "connecting" | "reconnecting">(
    "connecting",
  );
  const start = useRef(initialCursor);
  start.current = initialCursor;
  useEffect(() => {
    if (!id) return;
    const controller = new AbortController();
    const { signal } = controller;
    let cursor = start.current;
    let timer: ReturnType<typeof setTimeout>;
    let failures = 0;
    function refresh() {
      void cache.invalidateQueries({ queryKey: [kind, id] });
      void cache.invalidateQueries({ queryKey: [kind], exact: true });
      if (kind === "jobs")
        void cache.invalidateQueries({ queryKey: ["approvals"] });
      void cache.invalidateQueries({ queryKey: ["budget"] });
    }
    function connect(resource: string) {
      setStatus(failures ? "reconnecting" : "connecting");
      client
        .stream(
          kind,
          resource,
          cursor,
          signal,
          (sequence) => {
            if (signal.aborted) return;
            cursor = Math.max(cursor, sequence);
            refresh();
          },
          () => {
            if (signal.aborted) return;
            if (failures) refresh();
            failures = 0;
            setStatus("live");
          },
        )
        .then(() => {
          if (!signal.aborted) {
            refresh();
            retry(resource);
          }
        })
        .catch(() => {
          if (!signal.aborted) retry(resource);
        });
    }
    function retry(resource: string) {
      failures++;
      setStatus("reconnecting");
      timer = setTimeout(
        () => connect(resource),
        Math.min(12000, 500 * 2 ** Math.min(failures, 5)),
      );
    }
    connect(id);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [client, cache, id, kind]);
  return id ? status : "idle";
}
