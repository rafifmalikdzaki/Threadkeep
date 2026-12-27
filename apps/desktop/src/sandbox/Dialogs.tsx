import { useState } from "react";
import {
  ArrowDownToLine,
  Copy,
  Download,
  FilePlus2,
  Play,
  RotateCcw,
  ShieldCheck,
  Trash2,
} from "lucide-react";
import {
  Button,
  CopyButton,
  Input,
  Modal,
  Tabs,
  TabsItem,
  TabsPanel,
} from "../ui";
import { labels, type Draft, type Language } from "./contract";
import { blank, type Save, filename, maxScripts, project } from "./files";
import { statusText } from "./Output";
import type { Snapshot } from "./session";

export type Dialog =
  "help" | "new" | "file" | "delete" | "clear" | "export" | Snapshot;
type Props = {
  dialog: Dialog;
  save: Save;
  file: Draft;
  full: boolean;
  close: () => void;
  change: (dialog: Dialog) => void;
  create: (draft: Draft) => void;
  edit: (name: string, language: Language) => void;
  remove: () => void;
  clear: () => void;
  restore: (run: Snapshot) => void;
};

function RunReview({
  entry,
  restore,
  full,
  close,
}: {
  entry: Snapshot;
  restore: () => void;
  full: boolean;
  close: () => void;
}) {
  const [index, setIndex] = useState(0);
  const { script, outcome, elapsed } = entry;
  const values = [
    [
      outcome.log,
      outcome.error,
      outcome.value !== undefined
        ? JSON.stringify(JSON.parse(outcome.value), null, 2)
        : "",
    ]
      .filter(Boolean)
      .join("\n") || "No output.",
    script.source,
    script.input,
  ];
  return (
    <Modal title={filename(script)} close={close}>
      <div className="form-stack sb-modal">
        <p className="caption">
          {statusText[outcome.status]} in {elapsed} ms ·{" "}
          {entry.created.toLocaleString()}
        </p>
        <div className="sb-row">
          <Tabs
            aria-label="Run snapshot"
            idPrefix="snapshot"
            selectedIndex={index}
            onSelect={setIndex}
            size="compact"
          >
            {["Output", "Script", "data.json"].map((label, i) => (
              <TabsItem key={i} index={i} label={label} />
            ))}
          </Tabs>
          <CopyButton value={values[index]} label="Copy snapshot" />
        </div>
        {values.map((v, i) => (
          <TabsPanel
            key={i}
            index={i}
            selectedIndex={index}
            idPrefix="snapshot"
          >
            <pre className="sb-snapshot" tabIndex={0}>
              {v}
            </pre>
          </TabsPanel>
        ))}
        {full && (
          <p className="caption">Close a script to make room for a copy.</p>
        )}
        <footer className="actions">
          <Button variant="ghost" onClick={close}>
            Close
          </Button>
          <Button disabled={full} onClick={restore}>
            <RotateCcw size={15} />
            Restore as copy
          </Button>
        </footer>
      </div>
    </Modal>
  );
}

export function Dialogs({
  dialog,
  save,
  file,
  full,
  close,
  change,
  create,
  edit,
  remove,
  clear,
  restore,
}: Props) {
  const fresh = dialog === "new";
  const [name, setName] = useState(fresh ? "" : file.name);
  const [language, setLanguage] = useState<Language>(file.language);
  if (typeof dialog === "object")
    return (
      <RunReview
        entry={dialog}
        restore={() => restore(dialog)}
        full={full}
        close={close}
      />
    );
  if (dialog === "help")
    return (
      <Modal title="Inside the sandbox" close={close}>
        <div className="sb-help form-stack">
          <h3>
            <ShieldCheck size={17} />
            Local execution
          </h3>
          <p>
            Each run starts a fresh WebAssembly worker. Scripts get the JSON
            input as <code>data</code>. They have no access to your files,
            network, jobs, credentials or memory.
          </p>
          <p>
            Monty supports a subset of Python and its standard library. QuickJS
            runs synchronous JavaScript. Package installs, DOM APIs and live
            requests are unavailable.
          </p>
          <h3>
            <Play size={16} />
            Inspect a result
          </h3>
          <p>
            Use <code>print()</code> or <code>console.log()</code> for messages.
            End with a list of flat records to see a table. The chart uses the
            first column as labels and up to four numeric series in row order.
          </p>
          <p>
            Press Ctrl or ⌘ and Enter to run. Use Ctrl or ⌘ and F to find text.
            To move focus out of the editor, press Escape then Tab.
          </p>
          <h3>
            <Download size={16} />
            Save your work
          </h3>
          <p>
            Scripts and the last 20 runs stay in this session. Save a project to
            keep code and input together before reloading, closing or switching
            accounts. Opening a project never runs it.
          </p>
          <p className="caption">
            Each run has a 3 second deadline and a 16 MiB guest allocation
            budget. Scripts fit in 32 KiB, input in 64 KiB and output in 48 KiB.
            The WebView itself uses additional memory.
          </p>
        </div>
      </Modal>
    );
  if (dialog === "delete" || dialog === "clear") {
    const deleting = dialog === "delete";
    return (
      <Modal
        title={deleting ? `Close ${filename(file)}?` : "Clear run history?"}
        close={close}
      >
        <div className="form-stack">
          <p>
            {deleting
              ? "This removes the script, its input and its run history from this session. Save a project first to keep your edits."
              : "This removes all recorded output and previous versions. Your open scripts stay available."}
          </p>
          <footer className="actions">
            <Button variant="ghost" onClick={close}>
              Cancel
            </Button>
            <Button variant="destructive" onClick={deleting ? remove : clear}>
              {deleting ? "Close script" : "Clear history"}
            </Button>
          </footer>
        </div>
      </Modal>
    );
  }
  if (dialog === "export")
    return (
      <Modal title="Save a copy" close={close}>
        <div className="form-stack sb-modal">
          <p>
            Download the script and input together to reopen them on this
            device. Run history stays in this session.
          </p>
          <div className="sb-exports">
            {[
              ["Project", file.name + ".threadkeep.json", project(file)],
              ["Script only", filename(file), file.source],
              ["Input only", "data.json", file.input],
            ].map(([label, name, text]) => (
              <button
                key={label}
                type="button"
                onClick={() => {
                  save(name, text);
                  close();
                }}
              >
                <ArrowDownToLine size={17} />
                <strong>{label}</strong>
                <span>{name}</span>
              </button>
            ))}
          </div>
        </div>
      </Modal>
    );
  return (
    <Modal title={fresh ? "New script" : "Script settings"} close={close}>
      <form
        className="form-stack sb-modal"
        onSubmit={(e) => {
          e.preventDefault();
          if (fresh) create({ ...blank(language), name: name || "untitled" });
          else edit(name, language);
        }}
      >
        <label>
          File name
          <Input
            value={name}
            maxLength={48}
            autoFocus
            required={!fresh}
            placeholder="untitled"
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label>
          Language
          <select
            value={language}
            onChange={(e) => setLanguage(e.target.value as Language)}
          >
            <option value="python">{labels.python} · Monty</option>
            <option value="javascript">{labels.javascript} · QuickJS</option>
          </select>
        </label>
        {!fresh && (
          <div className="sb-file-actions">
            <Button
              type="button"
              size="compact"
              variant="secondary"
              disabled={full}
              onClick={() => create(file)}
            >
              <Copy size={15} />
              Duplicate
            </Button>
            <Button
              type="button"
              size="compact"
              variant="ghost"
              onClick={() => change("delete")}
            >
              <Trash2 size={15} />
              Close script
            </Button>
          </div>
        )}
        {full && (
          <p className="caption">
            Close a script to add another. This window holds {maxScripts}{" "}
            scripts.
          </p>
        )}
        <footer className="actions">
          <Button type="button" variant="ghost" onClick={close}>
            Cancel
          </Button>
          <Button type="submit" disabled={fresh && full}>
            {fresh && <FilePlus2 size={15} />}
            {fresh ? "Create script" : "Apply changes"}
          </Button>
        </footer>
      </form>
    </Modal>
  );
}
