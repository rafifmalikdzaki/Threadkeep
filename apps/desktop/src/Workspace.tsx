import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  CalendarClock,
  Cable,
  Database,
  Inbox,
  Search,
  ShieldCheck,
  Wallet,
} from "lucide-react";
import { type ChatModel, type ThreadkeepClient } from "./api";
import { rates, targetLabel } from "./Routing";
import { type Connection, ConnectionForm } from "./Connection";
import {
  Button,
  Busy,
  DataRow,
  Input,
  Modal,
  Notice,
  Textarea,
  timestamp,
  useAction,
} from "./ui";

const tools = [
  ["Approvals", ShieldCheck],
  ["Inbox", Inbox],
  ["Memory", Database],
  ["Schedules", CalendarClock],
  ["Spend & models", Wallet],
  ["Connection", Cable],
] as const;

export function Workspace({
  connection,
  models,
  onConnect,
  close,
  job,
  section,
}: {
  connection: Connection;
  models: ChatModel[];
  onConnect: (next: Connection) => void;
  close: () => void;
  job: (id: string) => void;
  section: number;
}) {
  const [index, setIndex] = useState(section);
  const { client } = connection;
  return (
    <Modal title="Workspace" close={close} wide>
      <div className="tools-layout">
        <nav aria-label="Workspace tools">
          {tools.map(([label, Icon], i) => (
            <button
              className="tool-nav"
              key={label}
              aria-current={i === index ? "page" : undefined}
              onClick={() => setIndex(i)}
            >
              <Icon size={16} />
              {label}
            </button>
          ))}
        </nav>
        <section className="tool-pane">
          <h2>{tools[index][0]}</h2>
          {index === 0 && <Approvals client={client} job={job} />}
          {index === 1 && <InboxView client={client} job={job} />}
          {index === 2 && <Memory client={client} />}
          {index === 3 && <Schedules client={client} />}
          {index === 4 && <Models connection={connection} models={models} />}
          {index === 5 && (
            <ConnectionForm current={connection} onConnect={onConnect} />
          )}
        </section>
      </div>
    </Modal>
  );
}

type ToolProps = { client: ThreadkeepClient; job: (id: string) => void };
function Approvals({ client, job }: ToolProps) {
  const reviews = useQuery({
    queryKey: ["approvals"],
    queryFn: () => client.listApprovals(),
    refetchInterval: 15000,
  });
  if (reviews.isPending) return <Busy />;
  if (reviews.error)
    return (
      <Notice error={reviews.error} retry={() => void reviews.refetch()} />
    );
  const rows = reviews.data ?? [];
  return (
    <>
      <p className="caption">
        Open a job to review the report and its destination.
      </p>
      {!rows.length && <p className="empty-line">No approval requests.</p>}
      {rows.map((r) => (
        <button
          className="list-row"
          key={r.approval_id}
          onClick={() => job(r.job_id)}
        >
          <div>
            <strong>
              {r.destination} · {r.status}
            </strong>
            <p>{r.rationale}</p>
            <p>{timestamp(r.created_at)}</p>
          </div>
          <ArrowUpRight size={17} />
        </button>
      ))}
    </>
  );
}

function InboxView({ client, job }: ToolProps) {
  const query = useQuery({
    queryKey: ["inbox"],
    queryFn: () => client.listInbox(),
  });
  if (query.isPending) return <Busy />;
  if (query.error)
    return <Notice error={query.error} retry={() => void query.refetch()} />;
  return (
    <>
      <p className="caption">Provider receipts from the local mock inbox.</p>
      {!query.data?.length && (
        <p className="empty-line">No messages delivered.</p>
      )}
      {query.data
        ?.slice()
        .reverse()
        .map((r) => (
          <details key={r.receipt_id} className="advanced">
            <summary>
              {r.destination} · {timestamp(r.created_at)}
            </summary>
            <dl className="data">
              <DataRow label="Receipt" value={r.receipt_id} copy />
            </dl>
            <pre className="json">{JSON.stringify(r.payload, null, 2)}</pre>
            {typeof r.payload.job_id === "string" && (
              <Button
                variant="secondary"
                size="compact"
                onClick={() => job(String(r.payload.job_id))}
              >
                Open job <ArrowUpRight size={14} />
              </Button>
            )}
          </details>
        ))}
    </>
  );
}

function Memory({ client }: { client: ThreadkeepClient }) {
  const [term, setTerm] = useState(""),
    [query, setQuery] = useState(""),
    [value, setValue] = useState("");
  const [remove, setRemove] = useState("");
  const records = useQuery({
    queryKey: ["memory", query],
    queryFn: () => client.searchMemory(query),
    enabled: !!query,
  });
  const action = useAction();
  return (
    <div className="form-stack">
      <form
        className="search-form"
        onSubmit={(e) => {
          e.preventDefault();
          if (term.trim() === query) void records.refetch();
          else setQuery(term.trim());
        }}
      >
        <Input
          aria-label="Search memory"
          placeholder="Search tenant memory"
          value={term}
          required
          onChange={(e) => setTerm(e.target.value)}
        />
        <Button variant="secondary" type="submit" disabled={!term.trim()}>
          <Search size={16} />
          Search
        </Button>
      </form>
      <Notice error={records.error || action.error} />
      {query && records.isPending && <Busy />}
      {query && records.data?.length === 0 && (
        <p className="caption">No matches for “{query}”.</p>
      )}
      {records.data?.map((r) => (
        <div className="tool-record" key={r.memory_id}>
          <p>{r.content}</p>
          <p className="caption">
            {r.kind} · {r.scope} · {timestamp(r.created_at)}
          </p>
          {remove === r.memory_id ? (
            <div className="actions">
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
                    await client.deleteMemory(r.memory_id);
                    setRemove("");
                    await records.refetch();
                  })
                }
              >
                Confirm deletion
              </Button>
            </div>
          ) : (
            <button
              className="inline-link"
              onClick={() => setRemove(r.memory_id)}
            >
              Delete
            </button>
          )}
        </div>
      ))}
      <form
        className="form-stack"
        onSubmit={(e) => {
          e.preventDefault();
          void action.run(async () => {
            const result = await client.addMemory(value.trim());
            setValue("");
            const q = result.content.split(/\s+/)[0];
            setTerm(q);
            setQuery(q);
            if (q === query) await records.refetch();
          });
        }}
      >
        <label>
          New shared memory
          <Textarea
            maxLength={4000}
            placeholder="Record a verified fact for this tenant"
            value={value}
            required
            onChange={(e) => setValue(e.target.value)}
          />
        </label>
        <footer className="actions">
          <Button type="submit" disabled={action.pending || !value.trim()}>
            Save memory
          </Button>
        </footer>
      </form>
    </div>
  );
}

function Schedules({ client }: { client: ThreadkeepClient }) {
  const query = useQuery({
    queryKey: ["schedules"],
    queryFn: () => client.listSchedules(),
  });
  const [thread, setThread] = useState("nightly-review"),
    [cron, setCron] = useState("0 9 * * *"),
    [zone, setZone] = useState("UTC"),
    [objective, setObjective] = useState("");
  const [removing, setRemoving] = useState(""),
    [notice, setNotice] = useState("");
  const action = useAction();
  return (
    <div className="form-stack">
      <Notice error={query.error || action.error} />
      {notice && (
        <p role="status" className="inline-hint">
          {notice}
        </p>
      )}
      {query.isPending ? (
        <Busy />
      ) : (
        query.data?.map((s) => (
          <div key={s.schedule_id} className="tool-record">
            <strong>{s.objective}</strong>
            <p>
              {s.cron_expression} · {s.timezone} · {s.thread_id}
            </p>
            {removing === s.schedule_id ? (
              <div className="actions">
                <Button
                  variant="ghost"
                  size="compact"
                  onClick={() => setRemoving("")}
                >
                  Keep
                </Button>
                <Button
                  variant="destructive"
                  size="compact"
                  disabled={action.pending}
                  onClick={() =>
                    void action.run(async () => {
                      await client.deleteSchedule(s.schedule_id);
                      setNotice("");
                      await query.refetch();
                    })
                  }
                >
                  Confirm deletion
                </Button>
              </div>
            ) : (
              <button
                className="inline-link"
                onClick={() => setRemoving(s.schedule_id)}
              >
                Delete
              </button>
            )}
          </div>
        ))
      )}
      <h3>New schedule</h3>
      <form
        className="form-stack"
        onSubmit={(e) => {
          e.preventDefault();
          void action.run(async () => {
            const result = await client.createSchedule({
              thread_id: thread.trim(),
              objective: objective.trim(),
              cron_expression: cron.trim(),
              timezone: zone.trim(),
            });
            setNotice(
              result.temporal_synced
                ? "Schedule registered in Temporal."
                : "Saved locally. Temporal did not confirm registration.",
            );
            setObjective("");
            await query.refetch();
          });
        }}
      >
        <label>
          Objective
          <Input
            value={objective}
            placeholder="Review nightly comparisons"
            required
            maxLength={2000}
            onChange={(e) => setObjective(e.target.value)}
          />
        </label>
        <label>
          Thread ID
          <Input
            value={thread}
            required
            maxLength={128}
            onChange={(e) => setThread(e.target.value)}
          />
        </label>
        <div className="fields">
          <label>
            Cron expression
            <Input
              value={cron}
              required
              minLength={5}
              onChange={(e) => setCron(e.target.value)}
            />
          </label>
          <label>
            Time zone
            <Input
              value={zone}
              required
              onChange={(e) => setZone(e.target.value)}
            />
          </label>
        </div>
        <footer className="actions">
          <Button type="submit" disabled={action.pending}>
            Create schedule
          </Button>
        </footer>
      </form>
    </div>
  );
}

function Models({
  connection: { client },
  models,
}: {
  connection: Connection;
  models: ChatModel[];
}) {
  const catalog = useQuery({
    queryKey: ["decision-models"],
    queryFn: () => client.decisionCatalog(),
  });
  const budget = useQuery({
    queryKey: ["budget"],
    queryFn: () => client.budgetSummary(),
  });
  const action = useAction();
  const [target, setTarget] = useState(""),
    [result, setResult] = useState("");
  const live = models.filter((m) => m.live);
  const b = budget.data;
  return (
    <div className="form-stack">
      {budget.isPending ? (
        <Busy />
      ) : budget.error ? (
        <Notice error={budget.error} />
      ) : (
        b && (
          <>
            <p className="balance">
              <strong>{"$" + b.remaining_usd}</strong> left of{" "}
              {"$" + b.daily_limit_usd} today
            </p>
            <dl className="data">
              <DataRow label="Reconciled" value={"$" + b.actual_usd} />
              <DataRow label="Reserved" value={"$" + b.reserved_usd} />
              <DataRow label="Unknown" value={"$" + b.unknown_usd} />
              <DataRow
                label="Usage"
                value={`${b.input_tokens} in / ${b.output_tokens} out · ${b.decision_count} decisions · ${b.chat_turn_count} chat turns`}
              />
            </dl>
          </>
        )
      )}
      <h3>Job routing</h3>
      <p className="caption">
        Choose models on each job or change them while waiting for input. Prices
        are in USD per million tokens.
      </p>
      {catalog.error ? (
        <Notice error={catalog.error} retry={() => void catalog.refetch()} />
      ) : catalog.data ? (
        <dl className="data">
          {catalog.data.models.map((m) => (
            <DataRow
              key={m.id}
              label={
                targetLabel(m) +
                (catalog.data.default.primary === m.id ? " · Default" : "")
              }
              value={m.provider === "fixture" ? "Free" : rates(m)}
            />
          ))}
        </dl>
      ) : (
        <Busy />
      )}
      <h3>General chat</h3>
      {!live.length ? (
        <p>
          Set <code>THREADKEEP_ENABLE_LIVE_CHAT=true</code> and configure
          Mistral, Gemini or an OpenAI-compatible endpoint on both the API and
          worker. Restart both services, then reconnect. The account needs the{" "}
          <code>chat:live</code> scope.
        </p>
      ) : (
        <>
          <p className="caption">
            Select these models in the composer. A capability check makes one
            live request and can incur charges.
          </p>
          {live.map((m) => (
            <div key={m.id} className="section-heading">
              <strong>{m.name}</strong>
              {target !== m.id ? (
                <Button
                  variant="secondary"
                  size="compact"
                  onClick={() => setTarget(m.id)}
                >
                  Check model
                </Button>
              ) : (
                <Button
                  size="compact"
                  disabled={action.pending}
                  onClick={() =>
                    void action.run(async () => {
                      const data = await client.probeModel(
                        m.provider === "fixture" ? undefined : m.provider,
                        m.name,
                      );
                      setResult(`${data.model}: ${data.detail}`);
                      setTarget("");
                      await budget.refetch();
                    })
                  }
                >
                  Run paid check
                </Button>
              )}
            </div>
          ))}
          {result && <p role="status">{result}</p>}
          <Notice error={action.error} />
        </>
      )}
    </div>
  );
}
