import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Database,
  LockKeyhole,
  Plus,
  Search,
  UsersRound,
  X,
} from "lucide-react";
import type { MemoryItem, ThreadkeepClient } from "./api";
import {
  Button,
  Busy,
  Input,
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
              Choose when to use saved notes. Chats can use private and shared
              notes. Jobs only use shared notes.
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
          <Notice error={records.error || action.error} />
          {status && (
            <p className="saved-note" role="status">
              {status}
            </p>
          )}
          {records.isFetching && <Busy>Looking up notes…</Busy>}
          {data && (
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
                        ? "Mem0 search enabled"
                        : "PostgreSQL"}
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
