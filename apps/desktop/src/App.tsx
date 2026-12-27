import { canChange, targetLabel } from "./Routing";
import { lazy, Suspense, useEffect, useState } from "react";
import {
  QueryClient,
  QueryClientProvider,
  useInfiniteQuery,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  Activity,
  ArrowUpRight,
  ChevronRight,
  CircleCheck,
  CircleDashed,
  CircleX,
  Clock3,
  FileText,
  History,
  Inbox,
  Menu,
  MessageSquare,
  MessageSquarePlus,
  Monitor,
  PanelLeft,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Settings2,
  SquareTerminal,
  Trash2,
  TrendingDown,
} from "lucide-react";
import {
  errorText,
  getDesktopConfig,
  type ChatSummary,
  type Comparison,
  type JobSummary,
  type ThreadkeepClient,
} from "./api";
import { connect, defaults, Disconnected, type Connection } from "./Connection";
import {
  Busy,
  Button,
  Input,
  Mark,
  Modal,
  Notice,
  Status,
  Tabs,
  TabsItem,
  TabsPanel,
  ThemeButton,
  finished,
  needsAttention,
  statusName,
  timestamp,
  titleFor,
  useAction,
} from "./ui";
const Workspace = lazy(() =>
  import("./Workspace").then((m) => ({ default: m.Workspace })),
);
import { JobForm, type Suggestion } from "./JobForm";
import { DecisionDialog, nextStep, type Decision } from "./Review";
import { Evidence, Timeline } from "./Inspector";
import { Thread } from "./Thread";
import { useUpdates } from "./streams";
import { SandboxHost, useSandbox } from "./sandbox/Host";

type View =
  | { kind: "job"; id: string }
  | { kind: "chat"; id?: string }
  | { kind: "empty" };
const tabs = ["Thread", "Timeline", "Evidence"];

export function App() {
  const [connection, setConnection] = useState<Connection>();
  const [error, setError] = useState("");
  useEffect(() => {
    let active = true;
    getDesktopConfig()
      .then((config) =>
        connect(
          config?.api_url || defaults.url,
          defaults.tenant,
          defaults.owner,
        ),
      )
      .then((c) => {
        if (active) setConnection(c);
      })
      .catch((e) => {
        if (active) setError(errorText(e));
      });
    return () => {
      active = false;
    };
  }, []);
  if (!connection)
    return error ? (
      <SandboxHost>
        <Disconnected error={error} onConnect={setConnection} />
      </SandboxHost>
    ) : (
      <main className="splash">
        <Mark size={36} />
        <Busy>Connecting to Threadkeep…</Busy>
      </main>
    );
  return (
    <Session
      key={connection.id}
      connection={connection}
      onConnect={setConnection}
    />
  );
}

type SessionProps = {
  connection: Connection;
  onConnect: (c: Connection) => void;
};
function Session(props: SessionProps) {
  const [cache] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: false,
            staleTime: 5000,
            refetchOnWindowFocus: true,
          },
        },
      }),
  );
  return (
    <QueryClientProvider client={cache}>
      <SandboxHost>
        <Workbench {...props} />
      </SandboxHost>
    </QueryClientProvider>
  );
}

function Workbench({ connection, onConnect }: SessionProps) {
  const { client, runtime } = connection;
  const sandbox = useSandbox();
  const cache = useQueryClient();
  const [selected, setSelected] = useState<View>();
  const [tab, setTab] = useState(0);
  const [list, setList] = useState(0);
  const [search, setSearch] = useState("");
  const [panel, setPanel] = useState<number>();
  const [form, setForm] = useState<Suggestion | null>();
  const [decision, setDecision] = useState<Decision>();
  const [manage, setManage] = useState<"rename" | "delete">();
  const [drawer, setDrawer] = useState(false);
  const [collapsed, setCollapsed] = useState(false);
  const [newNumber, setNewNumber] = useState(0);
  const jobs = useQuery({
    queryKey: ["jobs"],
    queryFn: () => client.listJobs(),
    refetchInterval: 15000,
  });
  const chats = useInfiniteQuery({
    queryKey: ["conversations"],
    initialPageParam: 0,
    queryFn: ({ pageParam }) => client.conversations(undefined, pageParam),
    getNextPageParam: (page, all) =>
      page.length === 100 ? 100 * all.length : undefined,
    refetchInterval: 30000,
  });
  const models = useQuery({
    queryKey: ["models"],
    queryFn: () => client.models(),
  });
  const items = jobs.data ?? [],
    history = chats.data?.pages.flat() ?? [];
  // Restore only an opaque ID for this window. Check it against the current
  // session's lists before opening it, even after a change of account.
  const selectionKey = "threadkeep:view:" + client.baseUrl;
  useEffect(() => {
    if (selected || !jobs.data || chats.isPending) return;
    let previous: string | null = null;
    try {
      previous = sessionStorage.getItem(selectionKey);
    } catch {
      // Restricted webviews can operate without browser storage.
    }
    const resumed = chats.data?.pages
      .flat()
      .find((c) => c.thread_id === previous);
    if (resumed && !resumed.job_id) {
      setSelected({ kind: "chat", id: resumed.thread_id });
      setList(1);
      return;
    }
    const pick =
      jobs.data.find((j) => j.job_id === previous) ??
      jobs.data.find(needsAttention) ??
      jobs.data[0];
    setSelected(pick ? { kind: "job", id: pick.job_id } : { kind: "empty" });
  }, [jobs.data, chats.data, chats.isPending, selectionKey, selected]);
  useEffect(() => {
    if (!selected) return;
    try {
      if (selected.kind !== "empty" && selected.id)
        sessionStorage.setItem(selectionKey, selected.id);
      else sessionStorage.removeItem(selectionKey);
    } catch {
      // Storage is optional. Server data remains authoritative.
    }
  }, [selectionKey, selected]);
  const jobId = selected?.kind === "job" ? selected.id : undefined;
  const chatId = selected?.kind === "chat" ? selected.id : undefined;
  const detail = useQuery({
    queryKey: ["jobs", jobId],
    queryFn: () => client.getJob(jobId!),
    enabled: !!jobId,
  });
  const job = detail.data?.job ?? items.find((j) => j.job_id === jobId);
  const chat = history.find((c) => c.thread_id === chatId);
  const step = detail.data ? nextStep(detail.data) : null;
  const stream = useUpdates(
    client,
    "jobs",
    jobId && detail.data && !finished(detail.data.job.status)
      ? jobId
      : undefined,
    detail.data?.timeline.at(-1)?.seq ?? 0,
  );
  const link = detail.data?.artifact_links?.find(
    (a) =>
      a.artifact_id === (detail.data?.comparison_ref ?? "comparison_" + jobId),
  );
  const artifact = useQuery({
    queryKey: ["artifact", link?.artifact_id, link?.signed_url],
    queryFn: () => client.fetchSignedArtifact(link!.signed_url),
    enabled: !!link,
    select: (file) => JSON.parse(file.body) as Comparison,
  });
  const error =
    jobs.error || models.error || chats.error || detail.error || artifact.error;

  function navigate(view: View) {
    setDrawer(false);
    setSearch("");
    setPanel(undefined);
    setDecision(undefined);
    setForm(undefined);
    setManage(undefined);
    setSelected(view);
    setTab(0);
    setList(view.kind === "chat" ? 1 : 0);
  }
  function selectJob(id: string) {
    navigate({ kind: "job", id });
  }
  function newChat() {
    setNewNumber((v) => v + 1);
    navigate({ kind: "chat" });
  }
  function create(s?: Suggestion) {
    setDrawer(false);
    setForm(s ?? null);
  }
  function refresh() {
    void cache.invalidateQueries();
  }
  function update(id?: string) {
    setDecision(undefined);
    if (id) selectJob(id);
    refresh();
  }
  function settings(section = 0) {
    setDrawer(false);
    setPanel(section);
  }
  useEffect(() => {
    function handle(e: KeyboardEvent) {
      if (sandbox.visible) return;
      if (e.key === "Escape") {
        setDrawer(false);
        return;
      }
      if (
        e.altKey ||
        (!e.metaKey && !e.ctrlKey) ||
        document.querySelector('[role="dialog"],dialog[open]')
      )
        return;
      if (e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCollapsed(false);
        if (matchMedia("(max-width: 760px)").matches) setDrawer(true);
        requestAnimationFrame(() =>
          document.querySelector<HTMLInputElement>("#queue-search")?.focus(),
        );
      }
      if (e.key.toLowerCase() === "n") {
        e.preventDefault();
        if (e.shiftKey) newChat();
        else create();
      }
    }
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  });
  const openChat = (id: string) => navigate({ kind: "chat", id });
  const chatMode = selected?.kind === "chat";
  const nav = (
    <Sidebar
      jobs={items}
      chats={history}
      connection={connection}
      list={list}
      setList={(v) => {
        setList(v);
        setSearch("");
      }}
      jobId={jobId}
      chatId={chatId}
      search={search}
      setSearch={setSearch}
      choose={selectJob}
      newJob={() => create()}
      newChat={newChat}
      openChat={openChat}
      loading={jobs.isPending || chats.isPending}
      settings={settings}
      openSandbox={() => {
        setDrawer(false);
        sandbox.open();
      }}
      loadMore={
        chats.hasNextPage ? () => void chats.fetchNextPage() : undefined
      }
    />
  );
  return (
    <div
      className={`shell ${collapsed ? "collapsed" : ""} ${drawer ? "nav-open" : ""}`}
    >
      {drawer && (
        <button
          className="scrim"
          onClick={() => setDrawer(false)}
          aria-label="Close navigation"
        />
      )}
      <aside className="sidebar" aria-label="Workspace navigation">
        {nav}
      </aside>
      <main className="stage">
        <header className="stage-head">
          <div className="head-left">
            <Button
              className="menu-mobile"
              size="icon-compact"
              variant="ghost"
              title="Navigation"
              aria-label="Navigation"
              onClick={() => setDrawer(true)}
            >
              <Menu />
            </Button>
            <Button
              className="menu-desktop"
              size="icon-compact"
              variant="ghost"
              title="Toggle sidebar"
              aria-label="Toggle sidebar"
              onClick={() => setCollapsed(!collapsed)}
            >
              <PanelLeft />
            </Button>
            <div>
              <h1 title={job?.objective ?? chat?.title}>
                {job
                  ? titleFor(job)
                  : chatMode
                    ? (chat?.title ?? (chatId ? "Conversation" : "New chat"))
                    : "Jobs"}
              </h1>
              {job ? (
                <div className="status-line">
                  <Status value={job.status} />
                  <span className="head-thread">{job.thread_id}</span>
                  {stream === "reconnecting" && (
                    <span role="status">Reconnecting…</span>
                  )}
                </div>
              ) : (
                <p className="caption">
                  {chatMode ? "Private conversation" : "Monitor and review"}
                </p>
              )}
            </div>
          </div>
          {job && (
            <Tabs
              className="view-tabs"
              size="compact"
              idPrefix="job-view"
              aria-label="Job view"
              selectedIndex={tab}
              onSelect={setTab}
            >
              {tabs.map((label, i) => (
                <TabsItem
                  key={label}
                  index={i}
                  icon={[MessageSquare, History, FileText][i]}
                  label={label}
                />
              ))}
            </Tabs>
          )}
          <div className="head-right">
            {chatId && (
              <>
                <Button
                  variant="ghost"
                  size="icon-compact"
                  title="Rename chat"
                  aria-label="Rename chat"
                  onClick={() => setManage("rename")}
                >
                  <Pencil />
                </Button>
                <Button
                  variant="ghost"
                  size="icon-compact"
                  title="Delete chat"
                  aria-label="Delete chat"
                  onClick={() => setManage("delete")}
                >
                  <Trash2 />
                </Button>
              </>
            )}
            <Button
              variant="ghost"
              size="icon-compact"
              title="Refresh"
              aria-label="Refresh"
              onClick={refresh}
            >
              <RefreshCw className={jobs.isFetching ? "spin" : ""} />
            </Button>
            <ThemeButton />
          </div>
        </header>
        {error && <Notice error={error} retry={refresh} />}
        {(!selected && !error) || (jobId && detail.isPending) ? (
          <Busy>Loading workspace…</Busy>
        ) : selected?.kind === "empty" ? (
          <Empty newJob={() => create()} newChat={newChat} />
        ) : null}
        {models.data && chatMode && (
          <Thread
            key={chatId ?? `new-${newNumber}`}
            client={client}
            models={models.data}
            id={chatId}
            openChat={openChat}
            openEvidence={() => setTab(2)}
            decision={setDecision}
            create={create}
            openSettings={() => settings(4)}
          />
        )}
        {job && detail.data && (
          <div className="job-panel" key={job.job_id}>
            <div
              className="thread-panel"
              id="job-view-panel-0"
              role="tabpanel"
              aria-labelledby="job-view-tab-0"
              hidden={tab !== 0}
            >
              {models.data && (
                <Thread
                  client={client}
                  models={models.data}
                  detail={detail.data}
                  comparison={artifact.data}
                  openChat={openChat}
                  openEvidence={() => setTab(2)}
                  decision={setDecision}
                  create={create}
                  openSettings={() => settings(4)}
                />
              )}
            </div>
            <TabsPanel
              idPrefix="job-view"
              index={1}
              selectedIndex={tab}
              className="reading-panel"
            >
              <Timeline detail={detail.data} />
            </TabsPanel>
            <TabsPanel
              idPrefix="job-view"
              index={2}
              selectedIndex={tab}
              className="reading-panel"
            >
              <Evidence
                detail={detail.data}
                client={client}
                decision={setDecision}
                comparison={artifact.data}
                refresh={refresh}
              />
            </TabsPanel>
            <footer className="job-foot">
              <span title={job.job_id}>
                Revision {job.revision} · {timestamp(job.updated_at)}
              </span>
              {!finished(job.status) && (
                <span className="live-label" title="Job event stream">
                  {stream === "live"
                    ? "Live"
                    : stream === "reconnecting"
                      ? "Reconnecting"
                      : "Connecting"}
                </span>
              )}
              {canChange(job) && (
                <button
                  className="inline-link quick-model"
                  aria-label="Change decision model"
                  onClick={() => setDecision("route")}
                >
                  <span>
                    {job.decision_route
                      ? targetLabel(job.decision_route.primary)
                      : "Decision model"}
                  </span>{" "}
                  <span>Change model</span>
                </button>
              )}
              {step && (
                <button
                  className="inline-link quick-review"
                  onClick={() => setDecision(step.action)}
                >
                  {step.label}
                </button>
              )}
              <button
                className="inline-link"
                onClick={() =>
                  setDecision(finished(job.status) ? "retry" : "cancel")
                }
              >
                {finished(job.status) ? "Retry job" : "Cancel job"}
              </button>
            </footer>
          </div>
        )}
      </main>
      {form !== undefined && (
        <JobForm
          client={client}
          runtime={runtime}
          suggestion={form ?? undefined}
          close={() => setForm(undefined)}
          started={update}
        />
      )}
      {panel !== undefined && (
        <Suspense fallback={<Busy />}>
          <Workspace
            connection={connection}
            models={models.data ?? []}
            close={() => setPanel(undefined)}
            job={selectJob}
            onConnect={(c) => {
              setPanel(undefined);
              onConnect(c);
              refresh();
            }}
            section={panel}
          />
        </Suspense>
      )}
      {decision && detail.data && (
        <DecisionDialog
          client={client}
          kind={decision}
          detail={detail.data}
          comparison={artifact.data}
          close={() => setDecision(undefined)}
          changed={update}
        />
      )}
      {manage && chatId && (
        <ManageChat
          id={chatId}
          title={chat?.title ?? ""}
          remove={manage === "delete"}
          client={client}
          close={() => setManage(undefined)}
          done={() => {
            if (manage === "delete") newChat();
            setManage(undefined);
            refresh();
          }}
        />
      )}
    </div>
  );
}

interface SidebarProps {
  connection: Connection;
  jobs: JobSummary[];
  chats: ChatSummary[];
  list: number;
  setList: (i: number) => void;
  jobId?: string;
  chatId?: string;
  search: string;
  setSearch: (s: string) => void;
  choose: (id: string) => void;
  openChat: (id: string) => void;
  newChat: () => void;
  newJob: () => void;
  settings: (section?: number) => void;
  openSandbox: () => void;
  loading: boolean;
  loadMore?: () => void;
}
function Sidebar({
  jobs,
  chats,
  connection,
  list,
  setList,
  jobId,
  chatId,
  search,
  setSearch,
  choose,
  openChat,
  newChat,
  newJob,
  settings,
  openSandbox,
  loading,
  loadMore,
}: SidebarProps) {
  const match = (v: string) =>
    v.toLowerCase().includes(search.trim().toLowerCase());
  const visible = jobs.filter((j) =>
    match([j.objective, j.thread_id, j.job_id, statusName(j.status)].join(" ")),
  );
  const threads = chats.filter((c) => match(c.title));
  const groups = [
    { label: "Needs attention", items: visible.filter(needsAttention) },
    {
      label: "In progress",
      items: visible.filter((j) => !needsAttention(j) && !finished(j.status)),
    },
    {
      label: "Recent",
      items: visible.filter((j) => !needsAttention(j) && finished(j.status)),
    },
  ];
  return (
    <>
      <div className="brand">
        <Mark size={26} />
        Threadkeep
      </div>
      <div className="quick-actions">
        <Button variant="secondary" onClick={newJob} title="New job · Ctrl N">
          <Plus size={16} />
          New job
        </Button>
        <Button
          variant="secondary"
          onClick={newChat}
          title="New chat · Ctrl Shift N"
        >
          <MessageSquarePlus size={15} />
          New chat
        </Button>
      </div>
      <div className="filter-box">
        <Search size={15} />
        <input
          type="search"
          id="queue-search"
          aria-label="Search workspace"
          placeholder={list ? "Search chats" : "Search jobs"}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        {!search && (
          <kbd>{/Mac/.test(navigator.platform) ? "⌘" : "Ctrl"} K</kbd>
        )}
      </div>
      <Tabs
        className="nav-tabs"
        idPrefix="categories"
        size="compact"
        selectedIndex={list}
        onSelect={setList}
        aria-label="Workspace lists"
      >
        <TabsItem index={0} label="Jobs" />
        <TabsItem index={1} label="Chats" />
      </Tabs>
      <div className="nav-scroll">
        {loading ? (
          <Busy />
        ) : (
          <>
            <TabsPanel idPrefix="categories" index={0} selectedIndex={list}>
              {groups.map((g) =>
                g.items.length ? (
                  <div className="nav-section" key={g.label}>
                    <h2>
                      {g.label}
                      <span>{g.items.length}</span>
                    </h2>
                    {g.items.map((j) => {
                      const Icon =
                        j.status === "waiting_approval"
                          ? TrendingDown
                          : j.status === "completed"
                            ? CircleCheck
                            : j.status === "waiting_user"
                              ? MessageSquare
                              : j.status === "failed" ||
                                  j.status === "cancelled"
                                ? CircleX
                                : j.status === "sleeping"
                                  ? Clock3
                                  : j.status === "reconciling"
                                    ? Inbox
                                    : j.status === "running"
                                      ? Activity
                                      : CircleDashed;
                      return (
                        <button
                          key={j.job_id}
                          title={`${j.objective}\n${j.thread_id}`}
                          className="nav-item"
                          aria-current={j.job_id === jobId ? "page" : undefined}
                          onClick={() => choose(j.job_id)}
                        >
                          <Icon size={17} />
                          <span>
                            <strong>{titleFor(j)}</strong>
                            <small>{statusName(j.status)}</small>
                          </span>
                        </button>
                      );
                    })}
                  </div>
                ) : null,
              )}
              {!visible.length && (
                <p className="nav-empty">
                  {search ? "No matching jobs" : "No jobs yet"}
                </p>
              )}
            </TabsPanel>
            <TabsPanel idPrefix="categories" index={1} selectedIndex={list}>
              <div className="nav-section">
                <h2>Recent chats</h2>
                {threads.map((c) => (
                  <button
                    key={c.thread_id}
                    title={c.title}
                    className="nav-item"
                    aria-current={c.thread_id === chatId ? "page" : undefined}
                    onClick={() =>
                      c.job_id ? choose(c.job_id) : openChat(c.thread_id)
                    }
                  >
                    <MessageSquare size={16} />
                    <span>
                      <strong>{c.title}</strong>
                      <small>
                        {c.job_id ? "Job thread · " : ""}
                        {timestamp(c.updated_at)}
                      </small>
                    </span>
                  </button>
                ))}
                {!threads.length && (
                  <p className="nav-empty">
                    {search ? "No matching chats" : "No saved conversations"}
                  </p>
                )}
                {loadMore && (
                  <Button variant="ghost" size="compact" onClick={loadMore}>
                    Load more
                  </Button>
                )}
              </div>
            </TabsPanel>
          </>
        )}
      </div>
      <div className="nav-bottom">
        <button className="tool-nav" onClick={openSandbox}>
          <SquareTerminal size={16} />
          Sandbox <ChevronRight size={15} />
        </button>
        <button className="tool-nav" onClick={() => settings(0)}>
          <Settings2 size={16} />
          Workspace <ChevronRight size={15} />
        </button>
        <button
          className="identity"
          onClick={() => settings(5)}
          title="Connection settings"
        >
          <span className="tile-icon">
            <Monitor size={17} />
          </span>
          <span>
            <strong>{connection.tenant}</strong>
            <small>
              {connection.runtime.auth_mode === "local_dev"
                ? "Local workspace"
                : connection.owner}
            </small>
          </span>
          <ArrowUpRight size={14} />
        </button>
      </div>
    </>
  );
}

function Empty({
  newJob,
  newChat,
}: {
  newJob: () => void;
  newChat: () => void;
}) {
  return (
    <div className="empty-view">
      <div className="example-art" aria-hidden="true">
        <svg viewBox="0 0 184 77" fill="none">
          <path
            d="M20 39h144M20 63h144M20 15h144"
            stroke="var(--line)"
            strokeDasharray="3 4"
          />
          <path
            d="M22 18l28 12 28-7 28 13 28-2 28 21"
            stroke="var(--brand)"
            strokeWidth="3"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle
            cx="22"
            cy="18"
            r="5"
            fill="var(--panel)"
            stroke="var(--brand)"
            strokeWidth="2"
          />
          <circle
            cx="162"
            cy="55"
            r="5.5"
            fill="var(--brand)"
            stroke="var(--panel)"
            strokeWidth="2"
          />
        </svg>
      </div>
      <h2>Run your first comparison</h2>
      <p>
        Compare two experiment runs and review the report before it goes to the
        mock inbox.
      </p>
      <div className="actions">
        <Button onClick={newJob}>
          <Plus size={16} />
          New job
        </Button>
        <Button onClick={newChat} variant="secondary">
          New chat
        </Button>
      </div>
    </div>
  );
}

function ManageChat({
  id,
  title,
  client,
  remove,
  close,
  done,
}: {
  id: string;
  title: string;
  client: ThreadkeepClient;
  remove: boolean;
  close: () => void;
  done: () => void;
}) {
  const [name, setName] = useState(title);
  const action = useAction();
  return (
    <Modal
      title={remove ? "Delete this chat?" : "Rename chat"}
      close={close}
      busy={action.pending}
    >
      <form
        className="form-stack"
        onSubmit={(e) => {
          e.preventDefault();
          void action.run(async () => {
            await client.changeChat(id, remove ? undefined : name.trim());
            done();
          });
        }}
      >
        {remove ? (
          <p>
            This removes the saved messages and drafts. Usage records remain.
          </p>
        ) : (
          <label>
            Title
            <Input
              value={name}
              onChange={(e) => setName(e.target.value)}
              required
              maxLength={100}
            />
          </label>
        )}
        <Notice error={action.error} />
        <footer className="actions">
          <Button type="button" variant="ghost" onClick={close}>
            Cancel
          </Button>
          <Button
            type="submit"
            disabled={action.pending || (!remove && !name.trim())}
            variant={remove ? "destructive" : "primary"}
          >
            {remove ? "Delete chat" : "Save"}
          </Button>
        </footer>
      </form>
    </Modal>
  );
}
