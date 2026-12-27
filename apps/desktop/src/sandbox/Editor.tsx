import { useLayoutEffect, useRef, useState, type RefObject } from "react";
import { EditorState, StateEffect, type Extension } from "@codemirror/state";
import {
  EditorView,
  crosshairCursor,
  drawSelection,
  dropCursor,
  highlightActiveLine,
  highlightActiveLineGutter,
  highlightSpecialChars,
  keymap,
  lineNumbers,
  placeholder,
} from "@codemirror/view";
import {
  defaultKeymap,
  history,
  historyKeymap,
  indentWithTab,
} from "@codemirror/commands";
import {
  autocompletion,
  closeBrackets,
  closeBracketsKeymap,
  completionKeymap,
} from "@codemirror/autocomplete";
import {
  bracketMatching,
  foldGutter,
  foldKeymap,
  HighlightStyle,
  indentOnInput,
  indentUnit,
  syntaxHighlighting,
} from "@codemirror/language";
import {
  highlightSelectionMatches,
  openSearchPanel,
  search,
  searchKeymap,
} from "@codemirror/search";
import { linter } from "@codemirror/lint";
import { javascript } from "@codemirror/lang-javascript";
import { json, jsonParseLinter } from "@codemirror/lang-json";
import { python } from "@codemirror/lang-python";
import { tags as t } from "@lezer/highlight";
import { Search } from "lucide-react";
import { CopyButton } from "../ui";
import { bytes, limits, type Language } from "./contract";

const colors = HighlightStyle.define([
  {
    tag: [t.keyword, t.controlKeyword, t.modifier, t.operatorKeyword],
    color: "var(--sb-keyword)",
  },
  { tag: [t.string, t.regexp, t.special(t.string)], color: "var(--brand-ink)" },
  {
    tag: [t.literal, t.number, t.atom, t.bool, t.null],
    color: "var(--sb-number)",
  },
  {
    tag: [
      t.function(t.variableName),
      t.function(t.propertyName),
      t.className,
      t.standard(t.variableName),
    ],
    color: "var(--sb-func)",
  },
  {
    tag: [t.propertyName, t.definition(t.propertyName), t.typeName],
    color: "var(--sb-property)",
  },
  { tag: t.comment, color: "var(--soft)", fontStyle: "italic" },
  { tag: t.invalid, color: "var(--bad)", textDecoration: "underline wavy" },
]);

function extensions(
  language: Language | "json",
  onChange: (text: string) => void,
  onOverflow: () => void,
): Extension[] {
  const isData = language === "json";
  const maxLength = isData ? limits.input : limits.source;
  return [
    lineNumbers(),
    highlightActiveLineGutter(),
    highlightSpecialChars(),
    history(),
    foldGutter(),
    drawSelection(),
    dropCursor(),
    EditorView.lineWrapping,
    indentOnInput(),
    syntaxHighlighting(colors),
    bracketMatching(),
    closeBrackets(),
    autocompletion({ maxRenderedOptions: 12, icons: false }),
    crosshairCursor(),
    highlightActiveLine(),
    highlightSelectionMatches(),
    search({ top: true }),
    keymap.of([
      ...closeBracketsKeymap,
      ...defaultKeymap,
      ...searchKeymap,
      ...historyKeymap,
      ...foldKeymap,
      ...completionKeymap,
      indentWithTab,
    ]),
    EditorState.tabSize.of(language === "python" ? 4 : 2),
    indentUnit.of(language === "python" ? "    " : "  "),
    EditorView.contentAttributes.of({
      "aria-label": isData ? "JSON input" : "Code editor",
      "aria-describedby": "sb-keys",
      spellcheck: "false",
      autocapitalize: "off",
      autocorrect: "off",
      "data-gramm": "false",
    }),
    EditorState.transactionFilter.of((tr) => {
      if (
        tr.docChanged &&
        (tr.newDoc.length > maxLength ||
          bytes(tr.newDoc.toString()) > maxLength)
      ) {
        queueMicrotask(onOverflow);
        return [];
      }
      return tr;
    }),
    EditorView.updateListener.of((update) => {
      if (update.docChanged) onChange(update.state.doc.toString());
    }),
    placeholder(
      isData
        ? "{}"
        : language === "python"
          ? 'print("Hello")'
          : 'console.log("Hello");',
    ),
    language === "python"
      ? python()
      : language === "javascript"
        ? javascript()
        : [json(), linter(jsonParseLinter())],
  ];
}

type EditMemory = { state: EditorState; scrollTop: number };
export type EditorCache = Map<string, EditMemory>;
type EditorProps = {
  id: string;
  language: Language | "json";
  value: string;
  cache: EditorCache;
  editorRef: RefObject<EditorView | null>;
  onChange: (value: string) => void;
  onOverflow: () => void;
};

// The cache is owned by one window/session. Keep separate cursors and undo
// stacks for script and data, even when moving through the run history.
export function Editor({
  id,
  language,
  value,
  onChange,
  onOverflow,
  cache,
  editorRef,
}: EditorProps) {
  const container = useRef<HTMLDivElement>(null);
  const latest = useRef({ onChange, onOverflow });
  latest.current = { onChange, onOverflow };
  const initial = useRef(value);
  useLayoutEffect(() => {
    const prior = cache.get(id);
    const config = extensions(
      language,
      (t) => latest.current.onChange(t),
      () => latest.current.onOverflow(),
    );
    const state =
      prior && prior.state.doc.toString() === initial.current
        ? prior.state.update({ effects: StateEffect.reconfigure.of(config) })
            .state
        : EditorState.create({ doc: initial.current, extensions: config });
    const view = new EditorView({ parent: container.current!, state });
    editorRef.current = view;
    if (prior) view.scrollDOM.scrollTop = prior.scrollTop;
    return () => {
      cache.set(id, { state: view.state, scrollTop: view.scrollDOM.scrollTop });
      editorRef.current = null;
      view.destroy();
    };
  }, [id, language, editorRef, cache]);
  useLayoutEffect(() => {
    const view = editorRef.current;
    if (view && view.state.doc.toString() !== value)
      view.dispatch({
        changes: { from: 0, to: view.state.doc.length, insert: value },
      });
  }, [editorRef, value]);
  return <div ref={container} className="sb-editor-host" />;
}

export function EditorActions({
  editorRef,
  value,
}: {
  editorRef: RefObject<EditorView | null>;
  value: string;
}) {
  return (
    <>
      <button
        type="button"
        className="sb-icon"
        onClick={() => {
          if (editorRef.current) openSearchPanel(editorRef.current);
        }}
        aria-label="Find in editor"
        title="Find in editor"
      >
        <Search />
      </button>
      <CopyButton label="Copy editor text" value={value} />
    </>
  );
}

export function Cursor({
  editorRef,
  docId,
}: {
  editorRef: RefObject<EditorView | null>;
  docId: string;
}) {
  const [position, setPosition] = useState("Ln 1, Col 1");
  useLayoutEffect(() => {
    const view = editorRef.current;
    if (!view) return;
    function read() {
      if (!view) return;
      const pos = view.state.selection.main.head;
      const line = view.state.doc.lineAt(pos);
      setPosition(`Ln ${line.number}, Col ${pos - line.from + 1}`);
    }
    read();
    document.addEventListener("selectionchange", read);
    return () => document.removeEventListener("selectionchange", read);
  }, [editorRef, docId]);
  return <span className="sb-cursor">{position}</span>;
}
