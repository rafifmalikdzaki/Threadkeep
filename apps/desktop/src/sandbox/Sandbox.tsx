import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type CSSProperties,
} from "react";
import type { EditorView } from "@codemirror/view";
import {
  ArrowLeft,
  Braces,
  ChevronDown,
  CircleHelp,
  CodeXml,
  Download,
  FileInput,
  ListStart,
  Menu,
  PanelLeft,
  Play,
  Square,
  SquareTerminal,
} from "lucide-react";
import { Button, Notice, Tabs, TabsItem, TabsPanel } from "../ui";
import {
  bytes,
  engines,
  labels,
  limits,
  parseData,
  sameCode,
  type Draft,
  type Language,
} from "./contract";
import {
  download,
  filename,
  maxScripts,
  project,
  readScript,
  readText,
} from "./files";
import { useSession, type Launch } from "./session";
import { Cursor, Editor, EditorActions, type EditorCache } from "./Editor";
import { Output, statusText } from "./Output";
import { Dialogs, type Dialog } from "./Dialogs";
import { Navigation } from "./Rail";
import { signal } from "./examples";
import "@fontsource-variable/geist-mono";
import "./sandbox.css";

function useMedia(query: string) {
  const [matches, setMatches] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const media = matchMedia(query);
    const change = () => setMatches(media.matches);
    change();
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, [query]);
  return matches;
}

type Props = { launch: Launch; visible: boolean; close?: () => void };
const clamp = (x: number) => Math.min(64, Math.max(36, x));

export default function Sandbox({ launch, visible, close }: Props) {
  const lab = useSession(launch);
  const { file, files, runs, last, pending, stop, start } = lab;
  const [dialog, setDialog] = useState<Dialog>();
  const [error, setError] = useState("");
  const [pane, setPane] = useState(0);
  const [split, setSplit] = useState(51);
  const [collapsed, setCollapsed] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const compact = useMedia("(max-width: 760px)");
  const narrow = useMedia("(max-width: 979px)");
  const mobileOutput = compact && pane === 2;
  const data = pane === 1;
  const text = data ? file.input : file.source;
  const busy = !!pending;
  const active = pending?.script ?? last?.script;
  const stale = !!active && !sameCode(file, active);
  const phase = pending?.phase ?? last?.outcome.status;
  const shown = narrow ? drawer : !collapsed;
  const surface = useRef<HTMLDivElement>(null);
  const editor = useRef<EditorView | null>(null);
  const scriptInput = useRef<HTMLInputElement>(null);
  const dataInput = useRef<HTMLInputElement>(null);
  const memory = useRef<EditorCache>(new Map());
  const docId = `${file.id}-${data ? "json" : file.language}`;
  const launched = useRef(launch);
  const heading = useRef<HTMLHeadingElement>(null);
  const max = data ? limits.input : limits.source;
  const key = /Mac|iPhone|iPad/.test(navigator.platform) ? "⌘" : "Ctrl";

  function report(e: unknown) {
    setError(e instanceof Error ? e.message : "Could not open this file.");
  }
  const saving = useRef(false);
  const save = useCallback((name: string, text: string) => {
    if (saving.current) return;
    saving.current = true;
    setError("");
    void download(name, text)
      .catch((reason: unknown) => {
        setError(
          typeof reason === "string"
            ? reason
            : "Could not save the file. Try another location.",
        );
      })
      .finally(() => {
        saving.current = false;
      });
  }, []);
  function returnToEditor() {
    setError("");
    setDrawer(false);
    setDialog(undefined);
    setPane(0);
  }
  function create(item: Draft) {
    returnToEditor();
    try {
      lab.add(item);
    } catch (e) {
      report(e);
    }
  }
  function show(next: Dialog) {
    setDrawer(false);
    setDialog(next);
  }
  function exit() {
    stop();
    setDrawer(false);
    setDialog(undefined);
    close?.();
  }
  function execute() {
    if (busy) return;
    setError("");
    if (compact) setPane(2);
    void start(file);
  }
  function format() {
    try {
      const formatted = JSON.stringify(parseData(file.input), null, 2);
      if (bytes(formatted) > limits.input)
        throw new Error("The formatted input exceeds 64 KiB.");
      lab.update({ input: formatted });
      setError("");
    } catch (e) {
      report(e);
    }
  }
  async function loadData(input: File) {
    try {
      const text = await readText(input, limits.input);
      parseData(text);
      lab.update({ input: text });
      setError("");
    } catch (e) {
      report(e);
    }
  }
  const jump = useCallback((line: number) => {
    setPane(0);
    requestAnimationFrame(() => {
      const view = editor.current;
      if (!view || line < 1 || line > view.state.doc.lines) return;
      view.dispatch({
        selection: { anchor: view.state.doc.line(line).from },
        scrollIntoView: true,
      });
      view.focus();
    });
  }, []);
  // Only the repository's bundled, immutable example runs on the first open.
  // A chat, project or job import always opens a new, unexecuted script.
  useLayoutEffect(() => {
    if (!visible) return;
    heading.current?.focus();
    if (launched.current !== launch) {
      launched.current = launch;
      if (launch.draft) create(launch.draft);
    }
  }, [launch, visible]);
  useEffect(() => {
    if (launch.draft || !visible) return;
    // Defer until mount completes so Strict Mode doesn't spin up two VMs.
    const timer = setTimeout(() => void start({ ...signal, id: 0 }), 0);
    return () => clearTimeout(timer);
  }, []);
  useEffect(() => {
    if (!narrow) setDrawer(false);
    if (!compact && pane === 2) setPane(0);
  }, [narrow, compact, pane]);
  useEffect(() => {
    for (const id of memory.current.keys()) {
      if (!files.some((f) => id.startsWith(f.id + "-")))
        memory.current.delete(id);
    }
  }, [files]);
  useEffect(() => {
    if (!visible || dialog || drawer) return;
    function handle(e: KeyboardEvent) {
      if (e.altKey || (!e.ctrlKey && !e.metaKey)) return;
      if (e.key === "Enter") {
        e.preventDefault();
        if (!e.repeat) execute();
      } else if (e.key.toLowerCase() === "s") {
        e.preventDefault();
        if (!e.repeat) save(file.name + ".threadkeep.json", project(file));
      }
    }
    window.addEventListener("keydown", handle, true);
    return () => window.removeEventListener("keydown", handle, true);
  });
  if (!visible) return null;

  const editorTabs = [
    { label: "Code", icon: CodeXml },
    { label: "data.json", icon: Braces },
  ];
  const tabs = compact
    ? [...editorTabs, { label: "Output", icon: SquareTerminal }]
    : editorTabs;
  const currentTab = compact ? pane : Math.min(pane, 1);
  const status = phase ? statusText[phase] : "Ready";
  const output = (
    <Output
      key={busy ? "active" : (last?.id ?? "ready")}
      name={file.name}
      outcome={pending ? undefined : last?.outcome}
      stale={stale}
      phase={pending?.phase}
      progress={pending?.log}
      goToLine={jump}
      save={save}
    />
  );
  return (
    <div className={`sb-shell ${shown && !narrow ? "" : "sb-compact"}`}>
      <Navigation
        files={files}
        selected={file}
        runs={runs}
        busy={busy}
        drawer={narrow}
        visible={shown}
        exit={close ? exit : undefined}
        dismiss={() => setDrawer(false)}
        show={show}
        open={() => {
          setDrawer(false);
          scriptInput.current?.click();
        }}
        select={(item) => {
          returnToEditor();
          lab.select(item.id);
        }}
        example={(draft) => {
          returnToEditor();
          try {
            lab.openExample(draft);
            if (compact) setPane(2);
          } catch (e) {
            report(e);
          }
        }}
      />
      <input
        ref={scriptInput}
        type="file"
        hidden
        accept=".py,.js,.json"
        aria-label="Script or project file"
        onChange={(e) => {
          const file = e.currentTarget.files?.[0];
          e.currentTarget.value = "";
          if (file) void readScript(file).then(create, report);
        }}
      />
      <input
        ref={dataInput}
        type="file"
        hidden
        accept=".json"
        aria-label="JSON data file"
        onChange={(e) => {
          const item = e.currentTarget.files?.[0];
          e.currentTarget.value = "";
          if (item) void loadData(item);
        }}
      />
      <main className="sb-stage">
        <header className="sb-top">
          {close && !shown && (
            <button
              type="button"
              aria-label="Back to workspace"
              title="Back to workspace"
              className="sb-icon"
              onClick={exit}
            >
              <ArrowLeft />
            </button>
          )}
          <button
            type="button"
            aria-label={narrow ? "Open file list" : "Toggle file list"}
            title="Scripts and examples"
            className="sb-icon sb-panel-button"
            aria-expanded={shown}
            onClick={() => {
              if (narrow) setDrawer(true);
              else setCollapsed(!collapsed);
            }}
          >
            {narrow ? <Menu /> : <PanelLeft />}
          </button>
          <h1 ref={heading} tabIndex={-1}>
            Sandbox
          </h1>
          <span className="sb-sep" aria-hidden="true">
            /
          </span>
          <button
            type="button"
            className="sb-name"
            aria-label={`Edit ${filename(file)}`}
            title={filename(file)}
            onClick={() => show("file")}
            disabled={busy}
          >
            <span>{filename(file)}</span>
            <ChevronDown size={14} />
          </button>
          <div className="sb-end">
            <button
              type="button"
              aria-label="Sandbox guide"
              title="Sandbox guide"
              className="sb-icon sb-guide"
              onClick={() => show("help")}
            >
              <CircleHelp />
            </button>
            <button
              type="button"
              aria-label="Save a copy"
              title={`Save a copy (${key} S)`}
              className="sb-quiet sb-save"
              onClick={() => show("export")}
            >
              <Download size={16} />
              <span>Save</span>
            </button>
            {busy ? (
              <Button
                className="sb-run"
                variant="destructive"
                aria-label="Stop"
                onClick={stop}
              >
                <Square size={13} fill="currentColor" />
                Stop
              </Button>
            ) : (
              <Button
                className="sb-run"
                aria-keyshortcuts="Control+Enter Meta+Enter"
                disabled={!file.source.trim()}
                title={`Run (${key} Enter)`}
                onClick={execute}
              >
                <Play size={14} fill="currentColor" />
                Run
                <kbd aria-hidden="true" data-shortcut={`${key} ↵`} />
              </Button>
            )}
          </div>
        </header>
        <div id="sb-keys" className="sr-only">
          Use Control or Command and Enter to run. Press Escape, then Tab to
          leave the editor.
        </div>
        {error && <Notice error={error} dismiss={() => setError("")} />}
        <div
          className="sb-surface"
          ref={surface}
          style={{ "--split": split + "%" } as CSSProperties}
        >
          <section aria-label="Editor" className="sb-edit">
            <div className="sb-pane-head">
              <Tabs
                selectedIndex={currentTab}
                onSelect={(i) => {
                  setPane(i);
                  setError("");
                }}
                idPrefix="source"
                aria-label="Sandbox files"
                size="compact"
              >
                {tabs.map(({ label, icon }, i) => (
                  <TabsItem label={label} icon={icon} key={i} index={i} />
                ))}
              </Tabs>
              {!mobileOutput && (
                <div className="sb-end">
                  {data && (
                    <>
                      <button
                        type="button"
                        className="sb-icon"
                        title="Import JSON data"
                        aria-label="Import JSON data"
                        onClick={() => dataInput.current?.click()}
                      >
                        <FileInput />
                      </button>
                      <button
                        type="button"
                        className="sb-icon"
                        title="Format JSON"
                        aria-label="Format JSON"
                        onClick={format}
                      >
                        <ListStart />
                      </button>
                    </>
                  )}
                  <EditorActions editorRef={editor} value={text} />
                </div>
              )}
            </div>
            {editorTabs.map((_, i) => (
              <TabsPanel
                key={i}
                index={i}
                selectedIndex={currentTab}
                idPrefix="source"
                className="sb-editor-panel"
              >
                {data && (
                  <div className="sb-data-hint">
                    The script reads this JSON as <code>data</code>.
                  </div>
                )}
                <Editor
                  key={docId}
                  id={docId}
                  value={text}
                  language={data ? "json" : file.language}
                  cache={memory.current}
                  editorRef={editor}
                  onChange={(value) =>
                    lab.update(data ? { input: value } : { source: value })
                  }
                  onOverflow={() =>
                    setError(
                      `This edit would exceed the ${max / 1024} KiB limit.`,
                    )
                  }
                />
              </TabsPanel>
            ))}
            {compact && (
              <TabsPanel
                index={2}
                selectedIndex={currentTab}
                idPrefix="source"
                className="sb-mobile-output"
              >
                {output}
              </TabsPanel>
            )}
          </section>
          {!compact && (
            <>
              <div
                className="sb-divider"
                role="separator"
                aria-label="Editor width"
                aria-orientation="vertical"
                tabIndex={0}
                aria-valuemin={36}
                aria-valuemax={64}
                aria-valuenow={Math.round(split)}
                title="Drag to resize. Double-click to reset."
                onDoubleClick={() => setSplit(51)}
                onKeyDown={(e) => {
                  const values: Record<string, number> = {
                    ArrowLeft: split - 2,
                    ArrowRight: split + 2,
                    Home: 36,
                    End: 64,
                    Enter: 51,
                  };
                  if (Object.hasOwn(values, e.key)) {
                    e.preventDefault();
                    setSplit(clamp(values[e.key]));
                  }
                }}
                onPointerDown={(e) =>
                  e.currentTarget.setPointerCapture(e.pointerId)
                }
                onPointerMove={(e) => {
                  if (
                    !e.currentTarget.hasPointerCapture(e.pointerId) ||
                    !surface.current
                  )
                    return;
                  const rect = surface.current.getBoundingClientRect();
                  setSplit(clamp((100 * (e.clientX - rect.left)) / rect.width));
                }}
              />
              {output}
            </>
          )}
        </div>
        <footer className="sb-foot">
          <label className="sb-language">
            <span className={`sb-dot sb-${file.language}`} />
            {labels[file.language]}
            <ChevronDown size={12} />
            <select
              aria-label="Runtime language"
              value={file.language}
              disabled={busy}
              onChange={(e) => {
                setPane(0);
                lab.update({ language: e.target.value as Language });
              }}
            >
              <option value="python">Python · Monty</option>
              <option value="javascript">JavaScript · QuickJS</option>
            </select>
          </label>
          <span className="sb-engine">{engines[file.language]}</span>
          {!mobileOutput && <Cursor docId={docId} editorRef={editor} />}
          <div className="sb-end">
            <button
              className="sb-limits"
              type="button"
              onClick={() => show("help")}
              title="Sandbox limits"
            >
              3 s limit <span>·</span> 16 MiB
            </button>
            <span role="status" className={`sb-status sb-${phase ?? "ready"}`}>
              <i />
              {status}
              {!busy && last && <b>{last.elapsed} ms</b>}
            </span>
          </div>
        </footer>
      </main>
      {dialog && (
        <Dialogs
          dialog={dialog}
          save={save}
          file={file}
          full={files.length >= maxScripts}
          close={() => setDialog(undefined)}
          create={create}
          edit={(name, language) => {
            lab.rename(name, language);
            returnToEditor();
          }}
          change={show}
          clear={() => {
            lab.clear();
            setDialog(undefined);
          }}
          remove={() => {
            lab.remove();
            returnToEditor();
          }}
          restore={(entry) => {
            returnToEditor();
            try {
              lab.restore(entry);
            } catch (e) {
              report(e);
            }
          }}
        />
      )}
    </div>
  );
}
