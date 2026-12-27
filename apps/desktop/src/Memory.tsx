import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  ChartNoAxesColumn,
  ChevronRight,
  Database,
  LockKeyhole,
  Plus,
  Search,
  UsersRound,
  X,
} from "lucide-react";
import type {
  MemoryItem,
  MemorySource,
  MemoryPreference,
  ThreadkeepClient,
} from "./api";
import {
  Button,
  Busy,
  Input,
  Modal,
  Notice,
  Textarea,
  timestamp,
  useAction,
} from "./ui";

type Props = { client: ThreadkeepClient };

export function NoteEditor({
  client,
  initial = "",
  close,
  saved,
}: Props & {
  initial?: string;
  close: () => void;
  saved: (item: MemoryItem) => void;
}) {
  const [value, setValue] = useState(initial);
  const [shared, setShared] = useState(false);
  const action = useAction();
  const cache = useQueryClient();
  const length = value.trim().length;
  return (
    <form
      className="form-stack note-editor"
      onSubmit={(event) => {
        event.preventDefault();
        if (!length || length > 4000) return;
        void action.run(async () => {
          const note = await client.addMemory(
            value.trim(),
            shared ? "tenant" : "private",
          );
          await cache.invalidateQueries({ queryKey: ["memory"] });
          saved(note);
        });
      }}
    >
      <label>
        Note
        <Textarea
          rows={4}
          autoFocus
          required
          placeholder="For example, use a short table for comparisons."
          value={value}
          onChange={(e) => setValue(e.target.value)}
        />
      </label>
      {length > 3600 && (
        <p className="caption" role="status">
          {length} / 4000 characters
          {length > 4000 ? " · Shorten this note before saving." : ""}
        </p>
      )}
      <div>
        <div
          role="group"
          aria-label="Who can use this note"
          className="note-scope"
        >
          <button
            type="button"
            aria-pressed={!shared}
            onClick={() => setShared(false)}
          >
            <LockKeyhole size={14} />
            Private
          </button>
          <button
            type="button"
            aria-pressed={shared}
            onClick={() => setShared(true)}
          >
            <UsersRound size={15} />
            Shared
          </button>
        </div>
        <p className="caption">
          {shared
            ? "Everyone in this workspace can read this note and include it in chats or job reviews."
            : "Only you can read this note. It can be included in chats when you turn on memory."}
        </p>
      </div>
      <Notice error={action.error} />
      <footer className="actions">
        <Button
          type="button"
          variant="ghost"
          onClick={close}
          disabled={action.pending}
        >
          Cancel
        </Button>
        <Button
          type="submit"
          loading={action.pending}
          disabled={action.pending || !length || length > 4000}
        >
          Save memory
        </Button>
      </footer>
    </form>
  );
}

export function Memory({ client }: Props) {
  const [term, setTerm] = useState("");
  const [query, setQuery] = useState("");
  const [editing, setEditing] = useState(false);
  const [remove, setRemove] = useState("");
  const [status, setStatus] = useState("");
  const cache = useQueryClient();
  const records = useQuery({
    queryKey: ["memory", query],
    queryFn: () => client.searchMemory(query),
    gcTime: 0,
    refetchOnWindowFocus: false,
  });
  const action = useAction();
  const data = records.data;
  function reset() {
    setTerm("");
    setQuery("");
    setRemove("");
    setStatus("");
  }
  return (
    <div className="form-stack notebook">
      {editing ? (
        <NoteEditor
          client={client}
          close={() => setEditing(false)}
          saved={(note) => {
            reset();
            setEditing(false);
            setStatus(
              note.scope === "private"
                ? "Private note saved."
                : "Note shared with this workspace.",
            );
          }}
        />
      ) : (
        <>
          <div className="section-heading">
            <p className="caption">
              Choose which notes to prefer or hide when you use memory in chat.
              Your choices are private. Jobs only use shared notes.
            </p>
            {data?.can_write && (
              <Button
                size="compact"
                onClick={() => {
                  setEditing(true);
                  setRemove("");
                }}
              >
                <Plus size={15} /> New note
              </Button>
            )}
          </div>
          <form
            className="search-form"
            onSubmit={(e) => {
              e.preventDefault();
              setStatus("");
              setRemove("");
              if (term.trim() === query) void records.refetch();
              else setQuery(term.trim());
            }}
          >
            <Input
              aria-label="Search memory"
              placeholder="Find a saved note"
              maxLength={512}
              value={term}
              onChange={(e) => {
                setTerm(e.target.value);
                if (!e.target.value) reset();
              }}
            />
            {query && (
              <Button
                type="button"
                variant="ghost"
                size="icon-compact"
                aria-label="Clear search"
                onClick={reset}
              >
                <X />
              </Button>
            )}
            <Button variant="secondary" type="submit">
              <Search size={16} /> Search
            </Button>
          </form>
          {!query && (
            <Evaluation client={client} configured={data?.prompt_policy} />
          )}
          <Notice error={records.error || action.error} />
          {status && (
            <p className="saved-note" role="status">
              {status}
            </p>
          )}
          {records.isPending && <Busy>Looking up notes…</Busy>}
          {data && !records.error && (
            <>
              <div className="section-heading notes-heading">
                <strong>{query ? "Matches" : "Recent notes"}</strong>
                <span className="caption">
                  <Database size={13} />
                  {data.backend === "mem0"
                    ? "Mem0 · Local"
                    : data.backend === "postgres-fallback"
                      ? "PostgreSQL · Mem0 unavailable"
                      : data.semantic_enabled
                        ? "Mem0 enabled"
                        : "PostgreSQL"}
                  {data.prompt_policy &&
                    data.backend !== "postgres-fallback" &&
                    " · " + profileLabel(data.prompt_policy)}
                </span>
              </div>
              {data.items.length === 0 && (
                <p className="caption">
                  {query
                    ? "No matching notes. Try a different search."
                    : "No notes saved yet."}
                </p>
              )}
              {data.items.map((note) => {
                const privateNote = note.scope === "private";
                const Scope = privateNote ? LockKeyhole : UsersRound;
                return (
                  <article
                    className="tool-record note-item"
                    key={note.memory_id}
                  >
                    <div className="section-heading">
                      <span className="caption">
                        <Scope size={14} />
                        {privateNote ? "Private" : "Shared"} ·{" "}
                        {note.kind === "episode" ? "Job summary · " : ""}
                        {timestamp(note.created_at)}
                      </span>
                      {note.can_delete && remove !== note.memory_id && (
                        <button
                          className="inline-link"
                          onClick={() => setRemove(note.memory_id)}
                        >
                          Delete
                        </button>
                      )}
                    </div>
                    <p>{note.content}</p>
                    {remove !== note.memory_id &&
                      data.can_write &&
                      note.preference && (
                        <RecallChoice
                          key={note.memory_id}
                          client={client}
                          note={note}
                        />
                      )}
                    {remove === note.memory_id && (
                      <div className="note-removal">
                        <p className="caption">
                          Remove from future searches? Existing replies will
                          stay in chat history.
                        </p>
                        <footer className="actions">
                          <Button
                            variant="ghost"
                            size="compact"
                            onClick={() => setRemove("")}
                          >
                            Keep
                          </Button>
                          <Button
                            variant="destructive"
                            size="compact"
                            disabled={action.pending}
                            onClick={() =>
                              void action.run(async () => {
                                await client.deleteMemory(note.memory_id);
                                setRemove("");
                                setStatus("Note deleted.");
                                await cache.invalidateQueries({
                                  queryKey: ["memory"],
                                });
                              })
                            }
                          >
                            Confirm deletion
                          </Button>
                        </footer>
                      </div>
                    )}
                  </article>
                );
              })}
              {data.items.length === 50 && (
                <p className="caption">
                  Showing 50 notes. Refine your search to find older notes.
                </p>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}

function profileLabel(policy: string, compact = false) {
  const [mode, limit] = policy.split("-");
  const name = mode.charAt(0).toUpperCase() + mode.slice(1);
  return (
    name + " · " + (compact ? "Top " + limit : "Up to " + limit + " per prompt")
  );
}

const preferenceOptions = [
  ["normal", "Auto", "Use this note when it matches"],
  ["prefer", "Prefer", "Move this note ahead of other matches"],
  ["hide", "Hide", "Leave this note out of future chats"],
] as const;

function RecallChoice({ client, note }: Props & { note: MemorySource }) {
  const action = useAction();
  const cache = useQueryClient();
  const current = note.preference ?? "normal";
  const change = (value: MemoryPreference) => {
    if (action.pending || current === value) return;
    void action.run(async () => {
      await client.setMemoryPreference(note.memory_id, value);
      await cache.invalidateQueries({ queryKey: ["memory"] });
    });
  };
  return (
    <>
      <div className="recall-choice" data-choice={current}>
        <span className="caption" role="status">
          {action.pending
            ? "Saving…"
            : current === "hide"
              ? "Hidden from my chats"
              : current === "prefer"
                ? "Preferred in my chats"
                : "Use when relevant"}
        </span>
        <div
          className="note-scope preference-control"
          role="group"
          aria-label="Use in my chats"
          aria-busy={action.pending}
        >
          {preferenceOptions.map(([value, label, description]) => (
            <button
              type="button"
              key={value}
              title={description}
              aria-pressed={current === value}
              aria-disabled={action.pending}
              onClick={() => change(value)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <Notice error={action.error} />
    </>
  );
}

export function MemoryDialog({
  client,
  threadId,
  turnId,
  close,
}: Props & { threadId: string; turnId: string; close: () => void }) {
  const sources = useQuery({
    queryKey: ["memory", "sources", threadId, turnId],
    queryFn: () => client.memorySources(threadId, turnId),
    retry: false,
    gcTime: 0,
  });
  const data = sources.data;
  return (
    <Modal title="Notes used for this reply" close={close}>
      <div className="form-stack notebook reply-sources">
        <Notice error={sources.error} retry={() => void sources.refetch()} />
        {sources.isPending && <Busy>Checking saved notes…</Busy>}
        {data && !sources.error && (
          <>
            {data.backend && (
              <div className="source-engine caption">
                <Database size={15} />
                <strong>
                  {data.backend === "mem0"
                    ? "Mem0 · Local"
                    : data.backend === "postgres-fallback"
                      ? "PostgreSQL · Mem0 unavailable"
                      : "PostgreSQL"}
                </strong>
                {data.backend === "mem0" && data.policy
                  ? profileLabel(data.policy)
                  : "Keyword search"}
              </div>
            )}
            {data.items.length > 0 && (
              <p className="caption">
                {data.can_write
                  ? "Prefer a note to move it up when it matches, or hide it from future chats. Only you see these choices."
                  : "These excerpts were included with your message."}
              </p>
            )}
            {data.items.map((note) => {
              const privateNote = note.scope === "private";
              const Scope = privateNote ? LockKeyhole : UsersRound;
              return (
                <article className="tool-record note-item" key={note.memory_id}>
                  <div className="section-heading">
                    <span className="caption">
                      <Scope size={14} />
                      {privateNote ? "Private" : "Shared"}
                    </span>
                  </div>
                  <p>{note.content}</p>
                  {data.can_write && (
                    <RecallChoice note={note} client={client} />
                  )}
                </article>
              );
            })}
            {data.count > data.items.length && (
              <p className="caption unavailable-notes">
                {data.count - data.items.length === 1
                  ? "One note is no longer available."
                  : "Some notes are no longer available."}{" "}
                The original reply stays in your history.
              </p>
            )}
          </>
        )}
        <footer className="actions">
          <Button variant="secondary" onClick={close}>
            Done
          </Button>
        </footer>
      </div>
    </Modal>
  );
}

const precision = new Intl.NumberFormat("en-US", {
  style: "percent",
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

function percent(value: string | null) {
  return value === null ? "—" : precision.format(Number(value));
}

function Evaluation({
  client,
  configured,
}: Props & { configured?: string | null }) {
  const { data } = useQuery({
    queryKey: ["recall-evaluation"],
    queryFn: () => client.recallEvaluation(),
    gcTime: 0,
    retry: false,
  });
  if (!data) return null;
  const verdict = {
    eligible:
      configured === data.candidate ? "In use" : "Eligible for activation",
    unchanged: "No change",
    rejected: "Candidate rejected",
  }[data.verdict];
  const removed = data.baseline_irrelevant - data.candidate_irrelevant;
  const kept =
    data.verdict === "eligible" &&
    data.losses === 0 &&
    data.variation_losses === 0 &&
    removed > 0;
  const rows: [string, string | number, string | number, number | null][] = [
    ["Relevant notes", data.baseline_hits, data.candidate_hits, data.gold],
    [
      "Irrelevant notes",
      data.baseline_irrelevant,
      data.candidate_irrelevant,
      null,
    ],
    [
      "Correctly left empty",
      data.baseline_abstentions,
      data.candidate_abstentions,
      data.no_match_queries,
    ],
  ];
  if (
    data.baseline_precision !== undefined &&
    data.candidate_precision !== undefined
  ) {
    rows.push([
      "Precision",
      percent(data.baseline_precision),
      percent(data.candidate_precision),
      null,
    ]);
  }
  if (
    data.baseline_snippet_bytes !== undefined &&
    data.candidate_snippet_bytes !== undefined
  ) {
    rows.push([
      "Snippet bytes",
      data.baseline_snippet_bytes.toLocaleString("en-US"),
      data.candidate_snippet_bytes.toLocaleString("en-US"),
      null,
    ]);
  }
  return (
    <details className="recall-review">
      <summary>
        <ChartNoAxesColumn size={16} />
        <strong>Recall evaluation</strong>
        <span className="caption">{verdict}</span>
        <ChevronRight className="review-expand" size={15} />
      </summary>
      <div className="recall-findings">
        <p className="caption">
          Local Mem0 · {data.queries} held-out synthetic questions ·{" "}
          {data.checks - data.failed} of {data.checks} behavior checks passed
        </p>
        {kept && (
          <p className="recall-change">
            {removed} fewer irrelevant {removed === 1 ? "note" : "notes"}. All
            previous relevant matches kept.
          </p>
        )}
        <table
          className="recall-results"
          aria-label="Retrieval on held-out questions"
        >
          <thead>
            <tr>
              <th scope="col">Result</th>
              <th scope="col">{profileLabel(data.baseline, true)}</th>
              <th scope="col">{profileLabel(data.candidate, true)}</th>
            </tr>
          </thead>
          <tbody>
            {rows.map(([label, before, after, total]) => (
              <tr key={label}>
                <th scope="row">{label}</th>
                <td>
                  {before}
                  {total !== null && ` / ${total}`}
                </td>
                <td>
                  {after}
                  {total !== null && ` / ${total}`}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {data.losses > 0 && (
          <p className="caption loss-count">
            The candidate missed a previously retrieved note on {data.losses}{" "}
            {data.losses === 1 ? "question" : "questions"}.
          </p>
        )}
        {data.variation_queries > 0 && (
          <p
            className={data.variation_losses ? "caption loss-count" : "caption"}
          >
            {data.variation_losses
              ? `A useful note was lost on ${data.variation_losses} of ${data.variation_queries} wording variations.`
              : `No useful matches lost across ${data.variation_queries} wording variations.`}
          </p>
        )}
        <div className="feedback-result">
          <strong>Preferred note ranked first</strong>
          <span>
            {data.preferred_before}/{data.pairs} before · {data.preferred_after}
            /{data.pairs} after
          </span>
        </div>
        <p className="caption">
          {profileLabel(data.feedback_policy, true)} ·{" "}
          {data.feedback_passed
            ? "Personal feedback checks passed"
            : "Personal feedback checks failed"}
        </p>
      </div>
    </details>
  );
}
