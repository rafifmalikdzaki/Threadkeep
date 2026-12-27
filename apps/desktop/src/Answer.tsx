import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useRef, useState } from "react";
import type { ComponentPropsWithoutRef } from "react";
import { Copy, Check } from "lucide-react";

// Treat every response as untrusted text. Images and remote navigation are inert
// in the webview, including markup supplied by a provider or a pasted file.
function Code({ children }: ComponentPropsWithoutRef<"pre">) {
  const ref = useRef<HTMLPreElement>(null);
  const [copied, setCopied] = useState("");
  return (
    <div className="code-block">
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
