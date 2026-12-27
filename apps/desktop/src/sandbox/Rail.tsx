import { useLayoutEffect, useRef } from "react";
import {
  Activity,
  ArrowLeft,
  ChartColumn,
  ChartSpline,
  CircleCheck,
  CircleDashed,
  CircleX,
  Ellipsis,
  FileCode2,
  FolderOpen,
  History,
  Layers3,
  Plus,
  ShieldCheck,
  Trash2,
  X,
} from "lucide-react";
import { Button, Mark, ThemeButton } from "../ui";
import type { Draft } from "./contract";
import { examples } from "./examples";
import { filename } from "./files";
import type { Document, Snapshot } from "./session";
import { statusText } from "./Output";
import type { Dialog } from "./Dialogs";

type Props = {
  files: Document[];
  selected: Document;
  runs: Snapshot[];
  busy: boolean;
  select: (file: Document) => void;
  example: (draft: Draft) => void;
  show: (dialog: Dialog) => void;
  open: () => void;
  exit?: () => void;
  dismiss?: () => void;
};

const icons = [Activity, ChartColumn, ChartSpline, Layers3];

function Rail({
  files,
  selected,
  runs,
  busy,
  select,
  example,
  show,
  open,
  exit,
  dismiss,
}: Props) {
  return (
    <div className="sb-nav">
      <div className="brand">
        <Mark size={24} />
        Threadkeep
        {dismiss && (
          <button
            type="button"
            className="sb-icon"
            aria-label="Close file list"
            onClick={dismiss}
          >
            <X />
          </button>
        )}
      </div>
      {exit && (
        <button className="sb-return" type="button" onClick={exit}>
          <ArrowLeft size={15} />
          Back to workspace
        </button>
      )}
      <div className="sb-create">
        <Button variant="secondary" disabled={busy} onClick={() => show("new")}>
          <Plus size={16} />
          New script
        </Button>
        <Button
          variant="secondary"
          disabled={busy}
          size="icon"
          title="Open a script or project"
          aria-label="Open a script or project"
          onClick={open}
        >
          <FolderOpen />
        </Button>
      </div>
      <div className="sb-nav-scroll">
        <section>
          <h2>
            Scripts<span>{files.length}</span>
          </h2>
          <div className="sb-files">
            {files.map((doc) => {
              const active = selected.id === doc.id;
              return (
                <div
                  key={doc.id}
                  className={`sb-file ${active ? "is-active" : ""}`}
                >
                  <button
                    type="button"
                    className="sb-nav-item"
                    title={filename(doc)}
                    aria-current={active ? "page" : undefined}
                    disabled={busy}
                    onClick={() => select(doc)}
                  >
                    <FileCode2 size={16} />
                    <span>{filename(doc)}</span>
                  </button>
                  {active && (
                    <button
                      type="button"
                      className="sb-icon"
                      title="Script settings"
                      aria-label="Script settings"
                      disabled={busy}
                      onClick={() => show("file")}
                    >
                      <Ellipsis />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        </section>
        <section>
          <h2>Examples</h2>
          {examples.map(({ title, draft }, i) => {
            const Icon = icons[i];
            return (
              <button
                key={draft.name}
                type="button"
                className="sb-nav-item"
                title={`Open and run ${filename(draft)}`}
                disabled={busy}
                onClick={() => example(draft)}
              >
                <Icon size={16} />
                <span>{title}</span>
                <small>{draft.language === "python" ? "Py" : "JS"}</small>
              </button>
            );
          })}
        </section>
        <section>
          <h2>
            Run history
            {runs.length > 0 && (
              <button
                type="button"
                className="sb-icon"
                title="Clear history"
                aria-label="Clear history"
                disabled={busy}
                onClick={() => show("clear")}
              >
                <Trash2 />
              </button>
            )}
          </h2>
          {!runs.length && (
            <p className="sb-empty-runs">
              <History size={15} />
              No runs this session
            </p>
          )}
          {runs.map((entry) => {
            const { outcome, elapsed, created, script } = entry;
            const Icon =
              outcome.status === "completed"
                ? CircleCheck
                : outcome.status === "stopped"
                  ? CircleDashed
                  : CircleX;
            return (
              <button
                type="button"
                key={entry.id}
                className={`sb-nav-item sb-history sb-${outcome.status}`}
                disabled={busy}
                onClick={() => show(entry)}
                title={`${filename(script)} · ${statusText[outcome.status]} · ${created.toLocaleTimeString()}`}
              >
                <Icon size={15} />
                <span>
                  <span className="sr-only">Review </span>
                  {filename(script)}
                  <small>
                    {created.toLocaleTimeString(undefined, {
                      hour: "2-digit",
                      minute: "2-digit",
                      second: "2-digit",
                    })}
                  </small>
                </span>
                <small>{elapsed} ms</small>
                <span className="sr-only">{statusText[outcome.status]}</span>
              </button>
            );
          })}
        </section>
      </div>
      <div className="sb-nav-foot">
        <button
          type="button"
          className="sb-nav-item"
          title="Sandbox help and limits"
          onClick={() => show("help")}
        >
          <ShieldCheck size={17} />
          <span>
            Local only<small>In this window</small>
          </span>
        </button>
        <ThemeButton />
      </div>
    </div>
  );
}

export function Navigation({
  drawer,
  visible,
  ...props
}: Props & { drawer: boolean; visible: boolean }) {
  const modal = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const el = modal.current;
    if (!el || !drawer || !visible) return;
    el.showModal();
    return () => el.close();
  }, [drawer, visible]);
  if (!visible) return null;
  if (!drawer)
    return (
      <aside aria-label="Sandbox navigation">
        <Rail {...props} dismiss={undefined} />
      </aside>
    );
  return (
    <dialog
      ref={modal}
      aria-label="Sandbox navigation"
      className="sb-drawer"
      onCancel={props.dismiss}
      onClick={(event) => {
        if (event.target === event.currentTarget) props.dismiss?.();
      }}
    >
      <Rail {...props} />
    </dialog>
  );
}
