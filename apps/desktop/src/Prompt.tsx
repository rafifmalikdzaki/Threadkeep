// Prompt Kit's PromptInput and ChatContainer patterns, adapted to Tahoe controls.
// The upstream MIT notice is in public/licenses/prompt-kit.txt.
import { useLayoutEffect, useRef, useState, type ReactNode } from "react";
import {
  ArrowDown,
  ArrowUp,
  ChevronDown,
  Database,
  Paperclip,
  Square,
  SquareDashedKanban,
} from "lucide-react";
import { StickToBottom, useStickToBottomContext } from "use-stick-to-bottom";
import { type ChatModel, type Intent } from "./api";
import { Button, Notice } from "./ui";

export function ChatContainer({ children }: { children: ReactNode }) {
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  return (
    <StickToBottom
      className="chat-container"
      role="log"
      aria-label="Thread"
      resize={reduced ? "instant" : "smooth"}
      initial="instant"
    >
      <StickToBottom.Content
        className="message-list"
        scrollClassName="message-scroll"
      >
        {children}
      </StickToBottom.Content>
      <JumpButton />
    </StickToBottom>
  );
}

function JumpButton() {
  const { isAtBottom, scrollToBottom } = useStickToBottomContext();
  return !isAtBottom ? (
    <Button
      className="jump"
      size="icon"
      variant="secondary"
      title="Jump to latest"
      aria-label="Jump to latest"
      onClick={() => void scrollToBottom()}
    >
      <ArrowDown />
    </Button>
  ) : null;
}

type Props = {
  models: ChatModel[];
  selected: ChatModel;
  select: (id: string) => void;
  value: string;
  change: (value: string) => void;
  submit: () => void;
  stop?: () => void;
  pending: boolean;
  job: boolean;
  intent: Intent;
  setIntent: (intent: Intent) => void;
  recall: boolean;
  onRecall?: (enabled: boolean) => void;
  focus: number;
};

export function modelLabel(model: ChatModel) {
  if (!model.live) return "Offline";
  return model.name;
}

export function PromptInput({
  models,
  selected,
  select,
  value,
  change,
  submit,
  stop,
  pending,
  job,
  intent,
  setIntent,
  recall,
  onRecall,
  focus,
}: Props) {
  const input = useRef<HTMLTextAreaElement>(null),
    file = useRef<HTMLInputElement>(null);
  const [error, setError] = useState("");
  const draft = intent === "draft";
  useLayoutEffect(() => {
    if (!input.current) return;
    input.current.style.height = "auto";
    input.current.style.height =
      Math.min(input.current.scrollHeight, 158) + "px";
  }, [value]);
  useLayoutEffect(() => {
    if (focus) input.current?.focus();
  }, [focus]);
  async function attach(chosen: File) {
    try {
      if (
        chosen.size > 48000 ||
        !/\.(txt|md|csv|json|log|py|js|ts|yaml|yml)$/i.test(chosen.name)
      )
        throw new Error("Choose a small plain-text, code or data file.");
      const content = await chosen.text();
      const next = `${value}${value ? "\n\n" : ""}${chosen.name}\n${content}`;
      if (next.length > 12000 || content.includes("\0"))
        throw new Error(
          "Attach plain text that fits within 12,000 characters.",
        );
      change(next);
      setError("");
      input.current?.focus();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not read the file.");
    }
  }
  const hint = draft
    ? "Describe a comparison to prepare…"
    : job
      ? "Ask about this job…"
      : "Ask anything…";
  return (
    <>
      <Notice error={error} dismiss={() => setError("")} />
      <div
        className="prompt"
        onClick={(e) => {
          if (e.currentTarget === e.target) input.current?.focus();
        }}
      >
        <textarea
          aria-label={
            draft ? "Job prompt" : job ? "Ask about this job" : "Message"
          }
          ref={input}
          value={value}
          onChange={(e) => change(e.target.value)}
          rows={1}
          maxLength={12000}
          placeholder={hint}
          onKeyDown={(e) => {
            if (
              e.key === "Enter" &&
              !e.shiftKey &&
              !e.nativeEvent.isComposing
            ) {
              e.preventDefault();
              if (!pending && !stop && value.trim()) submit();
            }
          }}
        />
        <div className="prompt-actions">
          <input
            hidden
            ref={file}
            type="file"
            aria-label="Choose text file"
            accept=".txt,.json,.md,.csv,.log,.py,.ts,.js,.yaml,.yml"
            onChange={(e) => {
              const chosen = e.target.files?.[0];
              e.target.value = "";
              if (chosen) void attach(chosen);
            }}
          />
          <Button
            variant="ghost"
            size="icon-compact"
            aria-label="Attach text"
            title="Insert text from a file"
            onClick={() => file.current?.click()}
          >
            <Paperclip />
          </Button>
          <button
            type="button"
            className="draft-toggle"
            aria-pressed={draft}
            onClick={() => {
              setIntent(draft ? "chat" : "draft");
              input.current?.focus();
            }}
            title="Prepare an editable job from your prompt"
          >
            <SquareDashedKanban size={15} /> Draft job
          </button>
          {onRecall && !draft && (
            <button
              type="button"
              className="draft-toggle recall-toggle"
              aria-label="Use memory"
              aria-pressed={recall}
              disabled={pending || !!stop}
              onClick={() => {
                onRecall(!recall);
                input.current?.focus();
              }}
              title="Include up to three matching notes in this message"
            >
              <Database size={15} />
              <span>Memory</span>
            </button>
          )}
          <span className="grow" />
          {value.length > 10500 && (
            <span className="caption">{value.length}/12000</span>
          )}
          <label
            className="model-picker"
            title={
              selected.live
                ? "This model uses paid inference"
                : "Offline fixture · Select a configured model for general chat"
            }
          >
            <i className={selected.live ? "live-dot" : "offline-dot"} />
            <span>{modelLabel(selected)}</span>
            <ChevronDown size={13} />
            <select
              aria-label="Chat model"
              value={selected.id}
              disabled={pending || !!stop}
              onChange={(e) => select(e.target.value)}
            >
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {modelLabel(m)}
                  {m.live ? " · Live" : " · Fixture"}
                </option>
              ))}
            </select>
          </label>
          <Button
            aria-label={stop ? "Stop reply" : "Send message"}
            title={stop ? "Stop reply" : "Send · Enter"}
            size="icon"
            className="send-button"
            disabled={pending || (!stop && !value.trim())}
            onClick={() => (stop ? stop() : submit())}
          >
            {stop ? (
              <Square fill="currentColor" />
            ) : (
              <ArrowUp strokeWidth={2.3} />
            )}
          </Button>
        </div>
      </div>
    </>
  );
}
