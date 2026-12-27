import { useCallback, useEffect, useRef, useState } from "react";
import {
  type Draft,
  type Language,
  type Outcome,
  type Phase,
} from "./contract";
import { checkSize, filename, maxScripts, uniqueName } from "./files";
import { signal } from "./examples";
import { run } from "./run";

export type Document = Draft & { id: number };
export type Snapshot = {
  id: number;
  script: Document;
  outcome: Outcome;
  created: Date;
  elapsed: number;
};
export type Launch = { draft?: Draft };
type Active = { script: Document; phase: Phase; log: string };

export function useSession(initial: Launch) {
  const next = useRef(1);
  const task = useRef<AbortController | undefined>(undefined);
  const [files, setFiles] = useState<Document[]>(() => [
    { ...(initial.draft ?? signal), id: 0 },
  ]);
  const [selection, setSelection] = useState(0);
  const [runs, setRuns] = useState<Snapshot[]>([]);
  const [pending, setPending] = useState<Active>();
  const file = files.find((d) => d.id === selection)!;
  const last = runs.find((r) => r.script.id === selection);

  const stop = useCallback(() => task.current?.abort(), []);
  useEffect(() => stop, [stop]);

  const start = useCallback(async (script: Document) => {
    if (task.current) return;
    const controller = new AbortController();
    task.current = controller;
    const created = new Date(),
      clock = performance.now();
    setPending({ script, phase: "starting", log: "" });
    const outcome = await run(script, controller.signal, (update) => {
      setPending({
        script,
        phase: "running",
        log: update.event === "print" ? update.text : "",
      });
    });
    const elapsed = Math.round(performance.now() - clock);
    const receipt = { id: next.current++, script, outcome, created, elapsed };
    setRuns((previous) => [receipt, ...previous].slice(0, 20));
    task.current = undefined;
    setPending(undefined);
  }, []);

  function add(draft: Draft) {
    if (files.length >= maxScripts)
      throw new Error(
        "Close a script before opening another. This session holds up to 12 scripts.",
      );
    const item = {
      ...checkSize(draft),
      name: uniqueName(draft.name, files),
      id: next.current++,
    };
    setFiles((prev) => [item, ...prev]);
    setSelection(item.id);
    return item;
  }
  function update(changes: Partial<Draft>) {
    setFiles((prev) =>
      prev.map((f) => (f.id === selection ? { ...f, ...changes } : f)),
    );
  }
  function rename(name: string, language: Language) {
    update({
      name: uniqueName(
        name,
        files.filter((s) => s.id !== selection),
      ),
      language,
    });
  }
  function remove() {
    const rest = files.filter((s) => s.id !== selection);
    const first = rest[0] ?? {
      id: next.current++,
      name: "untitled",
      language: file.language,
      source: "",
      input: "{}",
    };
    setFiles(rest.length ? rest : [first]);
    setSelection(first.id);
    setRuns((prev) => prev.filter((r) => r.script.id !== selection));
  }
  function restore(snapshot: Snapshot) {
    // Restore only the buffers. A new receipt requires an explicit run.
    return add(snapshot.script);
  }
  function openExample(draft: Draft) {
    const existing = files.find(
      (f) =>
        filename(f) === filename(draft) &&
        draft.source === f.source &&
        draft.input === f.input,
    );
    if (existing) setSelection(existing.id);
    // Always copy the trusted bundled source, never execute a restored buffer.
    void start(existing ? { ...draft, id: existing.id } : add(draft));
  }
  return {
    files,
    file,
    runs,
    last,
    pending,
    stop,
    start,
    select: setSelection,
    add,
    update,
    rename,
    remove,
    restore,
    openExample,
    clear: () => setRuns([]),
  };
}
