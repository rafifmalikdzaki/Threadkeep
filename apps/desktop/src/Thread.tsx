import { lazy, Suspense, useEffect, useState } from "react";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  ArrowRight,
  BookmarkPlus,
  ChevronRight,
  Database,
  FileText,
  FlaskConical,
  Pencil,
  RotateCcw,
} from "lucide-react";
import type {
  ChatModel,
  Comparison,
  EvidenceSnapshot,
  Intent,
  JobDetail,
  ThreadkeepClient,
  Turn,
} from "./api";
import {
  Busy,
  Button,
  CopyButton,
  DataRow,
  Mark,
  Modal,
  Notice,
  statusName,
  useAction,
  useRequestKey,
} from "./ui";
import { ChatContainer, PromptInput, modelLabel } from "./Prompt";
import { NoteEditor, MemoryDialog } from "./Memory";
import { Result } from "./Result";
import { useUpdates } from "./streams";
import type { Suggestion } from "./JobForm";
import type { Decision } from "./Review";

const Answer = lazy(() => import("./Answer"));

type Props = {
  client: ThreadkeepClient;
  models: ChatModel[];
  detail?: JobDetail;
  comparison?: Comparison;
  id?: string;
  openChat: (id: string) => void;
  openEvidence: () => void;
  decision: (kind: Decision) => void;
  create: (draft?: Suggestion) => void;
  openSettings: () => void;
};

export function Thread(props: Props) {
  const { client, detail, id } = props;
  const jobId = detail?.job.job_id;
  const linked = useQuery({
    queryKey: ["linked", jobId],
    queryFn: () => client.conversations(jobId),
    enabled: !!jobId,
  });
  if (jobId && linked.isPending) return <Busy>Opening thread…</Busy>;
  if (jobId && linked.error)
    return <Notice error={linked.error} retry={() => void linked.refetch()} />;
  return (
    <Discussion {...props} id={jobId ? linked.data?.[0]?.thread_id : id} />
  );
}

function Discussion({
  client,
  models,
  id,
  openChat,
  detail,
  comparison,
  create,
  openEvidence,
  decision,
  openSettings,
}: Props) {
  const cache = useQueryClient();
  const jobId = detail?.job.job_id;
  const history = useInfiniteQuery({
    queryKey: ["conversations", id],
    initialPageParam: 0,
    queryFn: ({ pageParam }) =>
      client.conversation(id!, pageParam || undefined),
    enabled: !!id,
    getNextPageParam: (page) =>
      page.has_older ? page.turns[0]?.thread_seq : undefined,
  });
  const revision = history.data?.pages[0].revision;
  const stream = useUpdates(
    client,
    "conversations",
    revision ? id : undefined,
    revision ?? 0,
  );
  const turns =
    history.data?.pages
      .slice()
      .reverse()
      .flatMap((page) => page.turns) ?? [];
  const latest = turns.at(-1);
  const pending = latest?.status === "queued" || latest?.status === "running";
  const [text, setText] = useState(""),
    [intent, setIntent] = useState<Intent>("chat");
  const permissions = useQuery({
    queryKey: ["decision-models"],
    queryFn: () => client.decisionCatalog(),
  });
  const [recall, setRecall] = useState(false);
  const [note, setNote] = useState<string>();
  const [sourceTurn, setSourceTurn] = useState<string>();
  const [saved, setSaved] = useState("");
  const [modelId, setModelId] = useState<string>();
  const [focus, setFocus] = useState(0);
  const [snapshot, setSnapshot] = useState<EvidenceSnapshot>();
  const [confirmed, setConfirmed] = useState<string>();
  const [livePrompt, setLivePrompt] = useState<{
    message: string;
    intent: Intent;
    recall: boolean;
    modelId: string;
  }>();
  const action = useAction(),
    request = useRequestKey();
  const selected =
    models.find((m) => m.id === (modelId ?? latest?.model_id)) ?? models[0];
  useEffect(() => {
    if (!pending && latest)
      void cache.invalidateQueries({
        queryKey: ["conversations"],
        exact: true,
      });
  }, [pending, latest?.turn_id, cache]);
  function prefill(message: string, mode: Intent = "chat") {
    setText(message);
    setRecall(false);
    setIntent(mode);
    setFocus((v) => v + 1);
  }
  async function deliver(message: string, mode: Intent, withNotes: boolean) {
    const payload = {
      message,
      intent: mode,
      model_id: selected.id,
      use_memory: withNotes,
      ...(!id && jobId ? { job_id: jobId } : {}),
    };
    const result = await client.sendTurn(
      id,
      payload,
      request.forValue([id, payload]),
    );
    request.reset();
    setRecall(false);
    setSaved("");
    setText("");
    setIntent("chat");
    setLivePrompt(undefined);
    if (jobId && !id)
      await cache.invalidateQueries({ queryKey: ["linked", jobId] });
    if (!jobId && !id) openChat(result.thread_id);
    await Promise.all([
      cache.invalidateQueries({
        queryKey: ["conversations", result.thread_id],
      }),
      cache.invalidateQueries({ queryKey: ["conversations"], exact: true }),
    ]);
    setFocus((v) => v + 1);
  }
  function submit(message = text.trim(), mode = intent) {
    if (!message || pending || action.pending) return;
    if (
      mode === "chat" &&
      /^(?:please )?(?:draft|create|prepare|set up|start|make|run) (?:an? |the )?(?:new )?(?:comparison|job|experiment)\b/i.test(
        message,
      )
    )
      mode = "draft";
    const withNotes =
      recall && mode === "chat" && !!permissions.data?.memory_available;
    if (selected.live && (confirmed !== selected.id || withNotes)) {
      setLivePrompt({
        message,
        intent: mode,
        recall: withNotes,
        modelId: selected.id,
      });
      return;
    }
    void action.run(() => deliver(message, mode, withNotes));
  }
  function stop() {
    if (!latest || !id) return;
    void action.run(async () => {
      await client.stopTurn(id, latest.turn_id);
      await history.refetch();
    });
  }
  if (id && history.isPending) return <Busy>Loading messages…</Busy>;
  if (history.error)
    return (
      <Notice error={history.error} retry={() => void history.refetch()} />
    );
  const empty = !detail && !id;
  const suggestions = detail
    ? ["Explain this result", "What would be sent?", "What happens next?"]
    : selected.live
      ? [
          "Outline a research plan",
          "Review a piece of code",
          "Draft a comparison",
        ]
      : ["Draft a comparison", "Set up a live model"];
  const composer = (
    <div className="prompt-dock">
      <Notice error={action.error} dismiss={action.clear} />
      {stream === "reconnecting" && (
        <p className="caption" role="status">
          Reconnecting to chat…
        </p>
      )}
      {(!turns.length || detail) && !pending && !text && (
        <div className="chip-row suggestions">
          {suggestions.map((label) => (
            <button
              type="button"
              className="chip"
              key={label}
              onClick={() => {
                if (label === "Set up a live model") {
                  openSettings();
                  return;
                }
                if (label === "Draft a comparison") {
                  prefill(
                    "Compare baseline 0.792 and candidate 0.765 on dataset ds-rev-2026-12 with threshold 0.020.",
                    "draft",
                  );
                  return;
                }
                prefill(
                  label === "Explain this result"
                    ? "Explain this result and the reporting threshold."
                    : label,
                );
              }}
            >
              {label}
            </button>
          ))}
        </div>
      )}
      {saved && (
        <p role="status" className="saved-note">
          {saved}{" "}
          <button className="inline-link" onClick={() => setSaved("")}>
            Dismiss
          </button>
        </p>
      )}
      {recall && intent === "chat" && (
        <p className="recall-hint">
          <Database size={14} /> Up to three matching private or shared notes
          for this message.
        </p>
      )}
      <PromptInput
        value={text}
        recall={recall}
        onRecall={permissions.data?.memory_available ? setRecall : undefined}
        change={setText}
        models={models}
        selected={selected}
        select={(m) => {
          setModelId(m);
          setConfirmed(undefined);
        }}
        pending={action.pending}
        stop={pending ? stop : undefined}
        submit={() => submit()}
        job={!!jobId}
        intent={intent}
        setIntent={(next) => {
          setIntent(next);
          setRecall(false);
        }}
        focus={focus}
      />
      {(empty || selected.live) && (
        <p className="mode-hint">
          {selected.live ? (
            `Live · Recent messages${jobId ? " and job evidence" : ""} go to ${selected.name}. Usage may incur charges.`
          ) : (
            <>
              Offline fixture for drafts and job summaries.{" "}
              <button className="inline-link" onClick={openSettings}>
                Configure general chat
              </button>
            </>
          )}
        </p>
      )}
    </div>
  );
  return (
    <div className={`thread-view ${empty ? "blank-chat" : ""}`}>
      {empty ? (
        <div className="greeting">
          <Mark size={36} />
          <h2>What would you like to work on?</h2>
        </div>
      ) : (
        <ChatContainer>
          {detail && (
            <Result
              detail={detail}
              comparison={comparison}
              decision={decision}
              evidence={openEvidence}
            />
          )}
          {history.hasNextPage && (
            <Button
              variant="ghost"
              className="load-more"
              disabled={history.isFetchingNextPage}
              onClick={() => void history.fetchNextPage()}
            >
              Load earlier messages
            </Button>
          )}
          {turns.map((turn) => (
            <Exchange
              key={turn.turn_id}
              turn={turn}
              save={permissions.data?.memory_writable ? setNote : undefined}
              sources={
                id &&
                permissions.data?.memory_available &&
                turn.memory_count > 0
                  ? () => setSourceTurn(turn.turn_id)
                  : undefined
              }
              snapshot={setSnapshot}
              draft={() =>
                create({ objective: turn.message, draft: turn.draft! })
              }
              edit={() => prefill(turn.message, turn.intent)}
              retry={
                !pending && turn === latest
                  ? () => submit(turn.message, turn.intent)
                  : undefined
              }
            />
          ))}
        </ChatContainer>
      )}
      {composer}
      {snapshot && (
        <EvidenceDialog
          snapshot={snapshot}
          close={() => setSnapshot(undefined)}
          openEvidence={() => {
            setSnapshot(undefined);
            openEvidence();
          }}
        />
      )}
      {sourceTurn && id && (
        <MemoryDialog
          client={client}
          threadId={id}
          turnId={sourceTurn}
          close={() => setSourceTurn(undefined)}
        />
      )}
      {note !== undefined && (
        <Modal title="Save to memory" close={() => setNote(undefined)}>
          <NoteEditor
            client={client}
            initial={note}
            close={() => setNote(undefined)}
            saved={(item) => {
              setNote(undefined);
              setSaved(
                item.scope === "private"
                  ? "Private note saved."
                  : "Note shared with this workspace.",
              );
            }}
          />
        </Modal>
      )}
      {livePrompt && (
        <Modal
          title="Send to a live model?"
          close={() => setLivePrompt(undefined)}
        >
          <div className="form-stack">
            <p>
              <strong>{modelLabel(selected)}</strong> will receive your message,
              up to ten previous exchanges
              {jobId
                ? ", and the job status, scores, and delivery evidence"
                : ""}
              {livePrompt.recall
                ? ", and up to three matching private or shared notes"
                : ""}
              . This may incur provider charges.
            </p>
            <p className="caption">
              {livePrompt.recall
                ? "This permission to include saved notes applies to this message only."
                : "This allows subsequent messages to this model in the open conversation."}{" "}
              Sending a message never approves a job.
            </p>
            <footer className="actions">
              <Button variant="ghost" onClick={() => setLivePrompt(undefined)}>
                Cancel
              </Button>
              <Button
                disabled={livePrompt.modelId !== selected.id}
                onClick={() => {
                  if (!livePrompt.recall) setConfirmed(selected.id);
                  const next = livePrompt;
                  setLivePrompt(undefined);
                  void action.run(() =>
                    deliver(next.message, next.intent, next.recall),
                  );
                }}
              >
                Send message <ArrowRight size={15} />
              </Button>
            </footer>
          </div>
        </Modal>
      )}
    </div>
  );
}

function Exchange({
  turn,
  sources,
  save,
  draft,
  snapshot,
  edit,
  retry,
}: {
  turn: Turn;
  sources?: () => void;
  save?: (text: string) => void;
  draft: () => void;
  snapshot: (e: EvidenceSnapshot) => void;
  edit: () => void;
  retry?: () => void;
}) {
  const loading = turn.status === "queued" || turn.status === "running";
  const count = turn.memory_count;
  const sourceText =
    count === 0
      ? "No matching notes"
      : count === 1
        ? "1 saved note"
        : count + " saved notes";
  return (
    <>
      <div className="user-wrap">
        <div className="user-message">{turn.message}</div>
        <div className="user-tools">
          <CopyButton value={turn.message} label="Copy message" />
          {save && (
            <button
              className="icon-action"
              title="Save message to memory"
              aria-label="Save message to memory"
              onClick={() => save(turn.message)}
            >
              <BookmarkPlus size={14} />
            </button>
          )}
          <button
            className="icon-action"
            title="Edit as a new message"
            aria-label="Edit as a new message"
            onClick={edit}
          >
            <Pencil size={13} />
          </button>
        </div>
      </div>
      <section
        className={
          turn.model_id === "fixture" && turn.memory_count
            ? "reply note-reply"
            : "reply"
        }
      >
        <Mark />
        <div>
          <div className="reply-label">
            <strong>
              {turn.model_id === "fixture" ? "Threadkeep" : turn.model_name}
            </strong>
            {turn.model_id === "fixture" && (
              <span className="caption">Offline</span>
            )}
            {turn.use_memory &&
              turn.status === "completed" &&
              (sources ? (
                <button
                  className="caption memory-used"
                  title="Review notes used for this reply"
                  aria-haspopup="dialog"
                  onClick={sources}
                >
                  <Database size={13} />
                  {sourceText}
                  <ChevronRight size={13} />
                </button>
              ) : (
                <span className="caption memory-used">
                  <Database size={13} />
                  {sourceText}
                </span>
              ))}
            {turn.evidence && (
              <button
                className="inline-link"
                onClick={() => snapshot(turn.evidence!)}
              >
                <FileText size={13} />
                Sources · r{turn.evidence.revision}
              </button>
            )}
          </div>
          {loading ? (
            <Busy>
              {turn.status === "queued" ? "Queued" : "Preparing reply…"}
            </Busy>
          ) : turn.status === "cancelled" ? (
            <p className="subtle">
              Reply stopped. A request already sent to a provider may still be
              billed.
            </p>
          ) : turn.error ? (
            <Notice error={turn.error} />
          ) : (
            <Suspense fallback={<p>{turn.answer}</p>}>
              <Answer text={turn.answer ?? ""} />
            </Suspense>
          )}
          {turn.draft && (
            <div className="review-action">
              <span className="tile-icon">
                <FlaskConical size={17} />
              </span>
              <div>
                <strong>Comparison draft</strong>
                <p>
                  {turn.draft.dataset_revision ?? "Dataset needed"} ·{" "}
                  {turn.draft.baseline_macro_f1 ?? "—"} →{" "}
                  {turn.draft.candidate_macro_f1 ?? "—"}
                </p>
              </div>
              <Button onClick={draft}>Review draft</Button>
            </div>
          )}
          {!loading && (
            <div className="message-tools">
              {turn.answer && (
                <CopyButton value={turn.answer} label="Copy reply" />
              )}
              {save && turn.answer && (
                <button
                  className="icon-action"
                  title="Save reply to memory"
                  aria-label="Save reply to memory"
                  onClick={() => save(turn.answer!)}
                >
                  <BookmarkPlus size={14} />
                </button>
              )}
              {retry && (
                <button
                  className="icon-action"
                  title="Send again"
                  aria-label="Send again"
                  onClick={retry}
                >
                  <RotateCcw size={14} />
                </button>
              )}
              {turn.model_id !== "fixture" && turn.answer && (
                <span className="caption">
                  {turn.input_tokens + turn.output_tokens} tokens ·{" "}
                  {turn.estimated_cost_usd
                    ? "$" + turn.estimated_cost_usd
                    : "Cost unknown"}
                </span>
              )}
            </div>
          )}
        </div>
      </section>
    </>
  );
}

function EvidenceDialog({
  snapshot: s,
  close,
  openEvidence,
}: {
  snapshot: EvidenceSnapshot;
  close: () => void;
  openEvidence: () => void;
}) {
  return (
    <Modal title={`Sources at revision ${s.revision}`} close={close}>
      <div className="form-stack">
        <p className="subtle">
          These are the recorded values available to the reply. The job may have
          changed since then.
        </p>
        <dl className="data">
          <DataRow label="Job" value={s.job_id} copy />
          <DataRow label="Status" value={statusName(s.status)} />
          {Object.entries(s)
            .filter(([key]) => !["job_id", "revision", "status"].includes(key))
            .map(([key, value]) => (
              <DataRow
                key={key}
                label={key.replaceAll("_", " ")}
                value={String(value)}
              />
            ))}
        </dl>
        <footer className="actions">
          <Button onClick={openEvidence}>View current evidence</Button>
        </footer>
      </div>
    </Modal>
  );
}
