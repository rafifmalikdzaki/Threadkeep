import {
  bytes,
  limits,
  validateScript,
  type Outcome,
  type Script,
  type Update,
} from "./contract";

const post = (value: Update) => self.postMessage(value);
export class OutputLimit extends Error {
  constructor() {
    super(
      "Output exceeded 48 KiB. Print fewer rows or return a smaller result.",
    );
  }
}
export class GuestError extends Error {
  constructor(
    message: string,
    readonly line?: number,
    readonly status: Outcome["status"] = "failed",
  ) {
    super(message);
  }
}

export type Environment = { ready: () => void; print: (text: string) => void };
type Execute = (
  script: Script,
  env: Environment,
) => Promise<string | undefined>;

/** The bridge sends only bounded text. Code and data are never persisted or logged. */
export function serve(execute: Execute) {
  self.onmessage = async ({ data }: MessageEvent<Script>) => {
    self.onmessage = null;
    let log = "";
    let used = 0;
    let last = -Infinity;
    let overflow = false;
    const print = (chunk: string) => {
      if (
        overflow ||
        chunk.length > limits.output - used ||
        (used += bytes(chunk)) > limits.output
      ) {
        overflow = true;
        throw new OutputLimit();
      }
      log += chunk;
      if (performance.now() - last > 80) {
        last = performance.now();
        post({ event: "print", text: log });
      }
    };
    let outcome: Outcome;
    try {
      const invalid = validateScript(data);
      if (invalid) throw new GuestError(invalid);
      const value = await execute(data, {
        ready: () => post({ event: "ready" }),
        print,
      });
      if (overflow || (value && bytes(value) + used > limits.output))
        throw new OutputLimit();
      outcome = { status: "completed", log, value };
    } catch (error) {
      if (overflow || error instanceof OutputLimit) {
        outcome = { status: "limit", log, error: new OutputLimit().message };
      } else if (error instanceof GuestError) {
        outcome = {
          status: error.status,
          log,
          error: error.message.slice(0, 4000),
          line: error.line,
        };
      } else {
        outcome = {
          status: "failed",
          log,
          error:
            "The local runtime could not finish. Try a smaller script or restart the sandbox.",
        };
      }
    }
    post({ event: "done", outcome });
  };
}
