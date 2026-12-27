/** The entire guest-facing input. Never send connection, session or UI state. */
export type Language = "python" | "javascript";
export type Script = { language: Language; source: string; input: string };
export type Draft = Script & { name: string };
export type Phase = "starting" | "running";
export type Status = "completed" | "failed" | "limit" | "timeout" | "stopped";
export type Outcome = {
  status: Status;
  log: string;
  /** Serialized, bounded result of the final expression. No HTML or object handles. */
  value?: string;
  error?: string;
  line?: number;
};
export type Update =
  | { event: "ready" }
  | { event: "print"; text: string }
  | { event: "done"; outcome: Outcome };

export const limits = {
  source: 32 * 1024,
  input: 64 * 1024,
  output: 48 * 1024,
  memory: 16 * 1024 * 1024,
  depth: 24,
  nodes: 8192,
  startupMs: 20_000,
  executionMs: 3_000,
} as const;
export const labels = { python: "Python", javascript: "JavaScript" } as const;
export const engines = { python: "Monty", javascript: "QuickJS" } as const;
export const suffix = { python: "py", javascript: "js" } as const;
export const bytes = (text: string) =>
  new TextEncoder().encode(text).byteLength;

// Both input and output are JSON data. Limit the tree before handing it to
// editors, table renderers or interpreters. Reject silently rounded integers.
export function parseData(text: string): unknown {
  const data: unknown = JSON.parse(text);
  let count = 0;
  function visit(node: unknown, depth: number) {
    if (depth > limits.depth || ++count > limits.nodes)
      throw new Error("Use a smaller or less deeply nested JSON value.");
    if (
      typeof node === "number" &&
      (!Number.isFinite(node) ||
        (Number.isInteger(node) && !Number.isSafeInteger(node)))
    )
      throw new Error("Keep large numbers in quotes to preserve their digits.");
    if (node && typeof node === "object") {
      for (const value of Object.values(node)) visit(value, depth + 1);
    }
  }
  visit(data, 0);
  return data;
}

export function validateScript(script: Script): string | undefined {
  if (script.language !== "python" && script.language !== "javascript")
    return "Choose Python or JavaScript.";
  if (bytes(script.source) > limits.source)
    return "Keep the script within 32 KiB.";
  if (!script.source.trim()) return "Write some code before running.";
  if (script.source.includes("\0"))
    return "Remove null characters from the script.";
  if (bytes(script.input) > limits.input)
    return "Keep data.json within 64 KiB.";
  try {
    parseData(script.input);
  } catch (error) {
    return (
      "Check data.json. " +
      (error instanceof Error ? error.message : "Enter valid JSON.")
    );
  }
}

export function sameCode(a: Script, b: Script) {
  return (
    a.source === b.source && a.input === b.input && a.language === b.language
  );
}
