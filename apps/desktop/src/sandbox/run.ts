import {
  bytes,
  limits,
  parseData,
  validateScript,
  type Outcome,
  type Script,
  type Update,
} from "./contract";

type Progress = (event: Exclude<Update, { event: "done" }>) => void;

/** Each run owns a fresh worker. Deadlines, aborts and stale messages are
 * handled outside the guest, even if its interpreter stops responding. */
export function run(
  script: Script,
  signal: AbortSignal,
  progress: Progress,
): Promise<Outcome> {
  const invalid = validateScript(script);
  if (invalid)
    return Promise.resolve({ status: "failed", log: "", error: invalid });

  return new Promise((resolve) => {
    let worker: Worker | undefined;
    let timer: ReturnType<typeof setTimeout>;
    let finished = false;
    let started = false;
    let log = "";

    function finish(outcome: Outcome) {
      if (finished) return;
      finished = true;
      clearTimeout(timer);
      signal.removeEventListener("abort", stop);
      worker?.terminate();
      resolve(outcome);
    }
    function stop() {
      finish({ status: "stopped", log });
    }
    function unavailable() {
      finish({
        status: "failed",
        log,
        error: started
          ? "The isolated worker exited. Try a smaller script or input."
          : "The local runtime could not start. Reload the sandbox and try again.",
      });
    }

    if (signal.aborted) return stop();
    signal.addEventListener("abort", stop, { once: true });
    timer = setTimeout(unavailable, limits.startupMs);
    try {
      worker =
        script.language === "python"
          ? new Worker(new URL("./python.worker.ts", import.meta.url), {
              type: "module",
            })
          : new Worker(new URL("./javascript.worker.ts", import.meta.url), {
              type: "module",
            });
      worker.onmessageerror = unavailable;
      worker.onerror = (e) => {
        e.preventDefault();
        unavailable();
      };
      worker.onmessage = ({ data }: MessageEvent<Update>) => {
        if (finished) return;
        if (data.event === "ready" && !started) {
          started = true;
          clearTimeout(timer);
          timer = setTimeout(
            () =>
              finish({
                status: "timeout",
                log,
                error:
                  "Stopped after 3 seconds. Reduce the workload or check for a loop.",
              }),
            limits.executionMs,
          );
          progress(data);
        } else if (data.event === "print") {
          log = data.text;
          progress(data);
        } else if (data.event === "done") {
          const result = data.outcome;
          if (bytes(result.log) + bytes(result.value ?? "") > limits.output) {
            finish({
              status: "limit",
              log: "",
              error: "Output exceeded 48 KiB.",
            });
            return;
          }
          if (result.value !== undefined) {
            try {
              parseData(result.value);
            } catch {
              finish({
                status: "limit",
                log: result.log,
                error: "Return a smaller JSON result with fewer nested values.",
              });
              return;
            }
          }
          finish(result);
        }
      };
      worker.postMessage({
        language: script.language,
        source: script.source,
        input: script.input,
      } satisfies Script);
    } catch {
      unavailable();
    }
  });
}
