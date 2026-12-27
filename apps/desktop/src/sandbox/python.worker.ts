import {
  Monty,
  MontyCrashedError,
  MontyRuntimeError,
  MontySyntaxError,
} from "@pydantic/monty/wasm";
import { limits } from "./contract";
import { GuestError, OutputLimit, serve } from "./worker";

// Plain objects with a __monty_type__ key have special meaning to the
// binding. Map every input record to an ordinary Python dict instead.
function readInput(text: string) {
  return JSON.parse(text, (_key, value: unknown) =>
    value && typeof value === "object" && !Array.isArray(value)
      ? new Map(Object.entries(value))
      : value,
  );
}

/** Monty returns Maps, tuples, sets, bigint and tagged values. Refuse cycles,
 * ambiguous keys and oversized expansions before sending a result to the UI. */
function serialize(value: unknown): string | undefined {
  if (value == null) return undefined;
  let size = 0,
    nodes = 0;
  function convert(item: unknown, depth: number): unknown {
    if (depth > limits.depth || ++nodes > limits.nodes)
      throw new GuestError(
        "Return a smaller, non-circular result.",
        undefined,
        "limit",
      );
    if (typeof item === "bigint") item = String(item);
    if (typeof item === "number" && !Number.isFinite(item)) item = String(item);
    if (typeof item === "string" && (size += item.length) > limits.output)
      throw new OutputLimit();
    if (item instanceof Map) {
      if (item.size > limits.nodes - nodes) throw new OutputLimit();
      const record: Record<string, unknown> = Object.create(null);
      for (const [key, part] of item) {
        if (
          !["string", "number", "bigint", "boolean"].includes(typeof key) ||
          Object.hasOwn(record, String(key))
        )
          throw new GuestError("Use unique text keys in the final dictionary.");
        if ((size += String(key).length) > limits.output)
          throw new OutputLimit();
        record[String(key)] = convert(part, depth + 1);
      }
      return record;
    }
    if (
      Array.isArray(item) ||
      item instanceof Set ||
      item instanceof Uint8Array
    ) {
      const count = item instanceof Set ? item.size : item.length;
      if (count > limits.nodes - nodes) throw new OutputLimit();
      const values: unknown[] = [];
      for (const element of item) values.push(convert(element, depth + 1));
      return values;
    }
    if (item && typeof item === "object") {
      // Non-dict values such as Decimal arrive as tagged Monty records.
      const record = item as Record<string, unknown>;
      if (record.__monty_type__ === "Decimal")
        return convert(record.value, depth + 1);
      return convert(new Map(Object.entries(record)), depth + 1);
    }
    return item;
  }
  return JSON.stringify(convert(value, 0));
}

serve(async (script, { ready, print }) => {
  const pool = await Monty.create({
    maxProcesses: 1,
    minProcesses: 1,
    maxCheckoutsPerWorker: 1,
    requestTimeout: limits.executionMs / 1000,
  });
  try {
    const session = await pool.checkout({
      limits: {
        maxMemory: limits.memory,
        maxRecursionDepth: 150,
        maxSuspensions: 256,
        maxTotalSleepSecs: 0,
        maxFeedDurationSecs: limits.executionMs / 1000,
      },
    });
    try {
      ready();
      // No mounts, host modules, name lookups, OS handlers or callbacks
      // other than the bounded print sink. Never invoke host Python.
      const result = await session.feedRun(script.source, {
        inputs: { data: readInput(script.input) },
        printCallback: (_stream, text) => print(text),
      });
      return serialize(result);
    } catch (error) {
      if (
        error instanceof MontyRuntimeError ||
        error instanceof MontySyntaxError
      ) {
        const message = error.display("traceback");
        const line =
          error instanceof MontyRuntimeError
            ? error.traceback().at(-1)?.line
            : Number(message.match(/line (\d+)/)?.[1]) || undefined;
        const kind = error.exception.typeName;
        throw new GuestError(
          message,
          line,
          kind === "MemoryError"
            ? "limit"
            : kind === "TimeoutError"
              ? "timeout"
              : "failed",
        );
      }
      if (error instanceof MontyCrashedError && error.timedOut)
        throw new GuestError(
          "The Python time limit was reached.",
          undefined,
          "timeout",
        );
      throw error;
    } finally {
      await session.close();
    }
  } finally {
    await pool.close();
  }
});
