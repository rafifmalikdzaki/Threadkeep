import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { isValidElement, useRef, useState } from "react";
import type { ComponentPropsWithoutRef } from "react";
import { Copy, Check, SquareTerminal } from "lucide-react";
import { useSandbox } from "./sandbox/Host";

function codeLanguage(children: ComponentPropsWithoutRef<"pre">["children"]) {
  if (
    !isValidElement<{ className?: string }>(children) ||
    children.type !== "code"
  )
    return;
  switch (children.props.className?.toLowerCase()) {
    case "language-py":
    case "language-python":
      return "python";
    case "language-js":
    case "language-javascript":
      return "javascript";
  }
}

// Treat every response as untrusted text. Images and remote navigation are inert
// in the webview, including markup supplied by a provider or a pasted file.
function Code({ children }: ComponentPropsWithoutRef<"pre">) {
  const ref = useRef<HTMLPreElement>(null);
  const sandbox = useSandbox();
  const language = codeLanguage(children);
  const [copied, setCopied] = useState("");
  return (
    <div className="code-block">
      <div className="code-tools">
        {language && (
          <button
            className="inline-link"
            onClick={() =>
              sandbox.open({
                language,
                name: "snippet",
                source: (ref.current?.textContent ?? "").replace(/\n$/, ""),
                input: "{}",
              })
            }
          >
            <SquareTerminal size={14} />
            Open in Sandbox
          </button>
        )}
        <button
          className="icon-action"
          title="Copy code"
          aria-label="Copy code"
          onClick={async () => {
            try {
              await navigator.clipboard.writeText(ref.current?.innerText ?? "");
              setCopied("Copied");
            } catch {
              setCopied("Select code to copy");
            }
            setTimeout(() => setCopied(""), 2000);
          }}
        >
          {copied ? (
            <>
              <Check size={14} />
              {copied}
            </>
          ) : (
            <Copy size={14} />
          )}
        </button>
      </div>
      <pre ref={ref}>{children}</pre>
    </div>
  );
}

export default function Answer({ text }: { text: string }) {
  return (
    <div className="answer">
      <Markdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          pre: ({ children }) => <Code>{children}</Code>,
          img: ({ alt }) => <span>{alt || "Image omitted"}</span>,
          a: ({ children, href }) => (
            <span className="passive-link">
              {children}
              {href && /^https?:\/\//.test(href) ? ` (${href})` : ""}
            </span>
          ),
          table: ({ children }) => (
            <div className="table-scroll">
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {text}
      </Markdown>
    </div>
  );
}
