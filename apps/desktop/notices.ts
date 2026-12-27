import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import type { Plugin } from "vite";

// The two workers are separate Rollup builds. Include their interpreters,
// the editor and the fonts in the notices shipped with each distribution.
export function notices() {
  const roots = new Set<string>();
  function collect(): Plugin {
    return {
      name: "collect-notices",
      apply: "build",
      renderChunk(_code, chunk) {
        for (const id of Object.keys(chunk.modules)) {
          const root = id
            .replace(/^\0/, "")
            .match(/^(.+\/node_modules\/(?:@[^/]+\/)?[^/]+)\//)?.[1];
          if (root) roots.add(root);
        }
      },
    };
  }
  const publish: Plugin = {
    name: "bundle-notices",
    apply: "build",
    generateBundle() {
      const texts = new Map<string, string>();
      for (const dir of roots) {
        const load = (name: string) =>
          readFileSync(join(dir, name), "utf8").trim();
        const { name, version } = JSON.parse(load("package.json"));
        const files = readdirSync(dir)
          .filter((item) =>
            /^(?:licen[cs]e|copyright|notice|ofl)(?:[.-].+)?$/i.test(item),
          )
          .sort();
        if (!files.length) this.warn("No license file in " + name);
        texts.set(name + " " + version, files.map(load).join("\n\n"));
      }
      const source = Array.from(texts.keys())
        .sort()
        .map((key) => "=== " + key + " ===\n\n" + texts.get(key) + "\n")
        .join("\n");
      this.emitFile({
        type: "asset",
        fileName: "licenses/dependencies.txt",
        source,
      });
    },
  };
  return { collect, publish };
}
