import { invoke, isTauri } from "@tauri-apps/api/core";
import { bytes, limits, suffix, type Draft, type Language } from "./contract";

export const filename = (draft: Draft) =>
  draft.name + "." + suffix[draft.language];
export const maxScripts = 12;
const projectFormat = "threadkeep.sandbox.v1";

export function cleanName(value: string) {
  return (
    value
      .trim()
      .replace(/\.(?:py|js)$/i, "")
      .replace(/[^\p{L}\p{N}\p{M} ._-]+/gu, "-")
      .replace(/^[. -]+|[. ]+$/g, "")
      .slice(0, 48)
      .trim() || "untitled"
  );
}

export function uniqueName(name: string, drafts: Draft[]) {
  const names = new Set(drafts.map((d) => d.name.toLowerCase()));
  const base = cleanName(name);
  for (let i = 1; ; i++) {
    const tail = i === 1 ? "" : "-" + i;
    const next = base.slice(0, 48 - tail.length) + tail;
    if (!names.has(next.toLowerCase())) return next;
  }
}

export function blank(language: Language): Draft {
  return { name: "untitled", language, source: "", input: "{}" };
}

export function project(draft: Draft) {
  // A run also includes a result, timestamps, etc. Only export the editor buffers.
  const { name, language, source, input } = draft;
  return JSON.stringify(
    { format: projectFormat, name, language, source, input },
    null,
    2,
  );
}

export function checkSize(draft: Draft) {
  if (bytes(draft.source) > limits.source)
    throw new Error("Scripts must fit within 32 KiB.");
  if (bytes(draft.input) > limits.input)
    throw new Error("Keep data.json within 64 KiB.");
  return draft;
}

export async function readText(file: File, max: number) {
  if (file.size > max)
    throw new Error(`Choose a file up to ${max / 1024} KiB.`);
  const value = await file.text();
  if (value.includes("\0"))
    throw new Error("Choose a UTF-8 text file without null characters.");
  return value;
}

export async function readScript(file: File): Promise<Draft> {
  if (/\.(py|js)$/i.test(file.name)) {
    const language = /\.py$/i.test(file.name) ? "python" : "javascript";
    return {
      ...blank(language),
      name: cleanName(file.name),
      source: await readText(file, limits.source),
    };
  }
  if (!/\.json$/i.test(file.name))
    throw new Error("Choose a Python, JavaScript or sandbox project file.");
  const raw = await readText(file, 640 * 1024);
  let parsed: Partial<Draft> & { format?: string };
  try {
    parsed = JSON.parse(raw);
  } catch {
    throw new Error("This project file is not valid JSON.");
  }
  if (
    parsed?.format !== projectFormat ||
    (parsed.language !== "python" && parsed.language !== "javascript") ||
    typeof parsed.name !== "string" ||
    typeof parsed.source !== "string" ||
    typeof parsed.input !== "string"
  )
    throw new Error(
      "Choose a saved sandbox project. To load JSON data, use the data.json tab.",
    );
  return checkSize({
    name: cleanName(parsed.name),
    language: parsed.language,
    source: parsed.source,
    input: parsed.input,
  });
}

export type Save = (name: string, text: string) => void;

export async function download(name: string, text: string) {
  if (isTauri()) {
    // WebKit downloads can silently land in the launch directory on Linux.
    // The only native capability is a user-confirmed save dialog.
    return invoke<void>("save_sandbox_file", { name, text });
  }
  const url = URL.createObjectURL(
    new Blob([text], { type: "application/octet-stream" }),
  );
  const link = document.createElement("a");
  link.download = name;
  link.href = url;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
