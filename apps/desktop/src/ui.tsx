import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import {
  Check,
  Copy,
  LoaderCircle,
  Monitor,
  Moon,
  Sun,
  TriangleAlert,
  X,
} from "lucide-react";
import { Button } from "tahoeui/source/ui/button";
import { Dialog, DialogContent, DialogTitle } from "tahoeui/source/ui/dialog";
import { errorText, type JobSummary } from "./api";

export { Button };
export { Input } from "tahoeui/source/ui/input";
export { Textarea } from "tahoeui/source/ui/textarea";
export { Tabs, TabsItem, TabsPanel } from "tahoeui/source/ui/tabs";

const labels: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  waiting_user: "Needs input",
  waiting_approval: "Awaiting approval",
  reconciling: "Check delivery",
  completed: "Completed",
  cancelled: "Cancelled",
  failed: "Failed",
  waiting_timer: "Scheduled",
  sleeping: "Sleeping",
  paused: "Paused",
  unknown: "Unknown",
};
export function words(value: string) {
  return value.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());
}
export const statusName = (status: string) => labels[status] ?? words(status);
export const needsAttention = (job: JobSummary) =>
  ["waiting_approval", "waiting_user", "reconciling", "failed"].includes(
    job.status,
  );
export const finished = (status: string) =>
  ["completed", "cancelled", "failed"].includes(status);
export function titleFor(job: JobSummary) {
  const title = job.objective.trim().split(/[.!?]\s|\n/, 1)[0];
  if (title && title.length <= 56) return title;
  const short = job.objective.slice(0, 56).replace(/\s+\S*$/, "");
  return short.trimEnd() + "…";
}
export const timestamp = (value: string) =>
  new Date(value).toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
export function Mark({ size = 21 }: { size?: number }) {
  return (
    <svg
      aria-hidden="true"
      className="brand-mark"
      width={size}
      height={size}
      viewBox="0 0 32 32"
    >
      <rect width="32" height="32" rx="8" fill="var(--ink)" />
      <path d="M7 7h18v4.3h-6.7V25h-4.6V11.3H7z" fill="var(--mark)" />
    </svg>
  );
}

export function Status({ value }: { value: string }) {
  return (
    <span className={`state state-${value}`}>
      <i />
      {statusName(value)}
    </span>
  );
}

export function Busy({ children = "Loading…" }: { children?: ReactNode }) {
  return (
    <div className="busy" role="status">
      <LoaderCircle size={17} className="spin" />
      {children}
    </div>
  );
}

export function Notice({
  error,
  retry,
  dismiss,
}: {
  error: unknown;
  retry?: () => void;
  dismiss?: () => void;
}) {
  if (!error) return null;
  return (
    <div className="notice" role="alert">
      <TriangleAlert size={16} />
      <span>{typeof error === "string" ? error : errorText(error)}</span>
      {retry && (
        <Button variant="secondary" onClick={retry} size="compact">
          Retry
        </Button>
      )}
      {dismiss && (
        <Button
          size="icon-compact"
          variant="ghost"
          onClick={dismiss}
          aria-label="Dismiss"
        >
          <X />
        </Button>
      )}
    </div>
  );
}

export function Modal({
  title,
  close,
  wide,
  children,
  busy = false,
}: {
  title: string;
  close: () => void;
  wide?: boolean;
  children: ReactNode;
  busy?: boolean;
}) {
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next && !busy) close();
      }}
    >
      <DialogContent
        className="tk-modal"
        size={wide ? "xl" : "lg"}
        showCloseButton={!busy}
      >
        <DialogTitle className="modal-title">{title}</DialogTitle>
        {children}
      </DialogContent>
    </Dialog>
  );
}

export function CopyButton({
  value,
  label = "Copy",
}: {
  value: string;
  label?: string;
}) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  useEffect(() => {
    if (state !== "idle") {
      const t = setTimeout(() => setState("idle"), 2200);
      return () => clearTimeout(t);
    }
  }, [state]);
  const name =
    state === "copied" ? "Copied" : state === "failed" ? "Copy failed" : label;
  return (
    <button
      className="icon-action"
      aria-label={name}
      title={name}
      onClick={async () => {
        try {
          await navigator.clipboard.writeText(value);
          setState("copied");
        } catch {
          setState("failed");
        }
      }}
      type="button"
    >
      {state === "copied" ? <Check size={14} /> : <Copy size={14} />}
      {state === "failed" && <span role="status">Select text to copy</span>}
    </button>
  );
}

export function DataRow({
  label,
  value,
  copy,
}: {
  label: string;
  value: string;
  copy?: boolean;
}) {
  return (
    <div className="data-row">
      <dt>{label}</dt>
      <dd>
        {value}
        {copy && <CopyButton value={value} label={`Copy ${label}`} />}
      </dd>
    </div>
  );
}

export function useAction() {
  const [pending, setPending] = useState(false);
  const running = useRef(false);
  const [error, setError] = useState<string>();
  async function run(work: () => Promise<void>) {
    if (running.current) return;
    running.current = true;
    setPending(true);
    setError(undefined);
    try {
      await work();
    } catch (e) {
      setError(errorText(e));
    } finally {
      running.current = false;
      setPending(false);
    }
  }
  return { pending, error, run, clear: () => setError(undefined) };
}

// Reuse the same request key after transport errors, until the user changes the payload.
export function useRequestKey() {
  const last = useRef<{ serialized: string; key: string } | null>(null);
  return {
    forValue(value: unknown) {
      const serialized = JSON.stringify(value);
      if (last.current?.serialized !== serialized)
        last.current = { serialized, key: crypto.randomUUID() };
      return last.current.key;
    },
    reset() {
      last.current = null;
    },
  };
}

const themes = ["system", "light", "dark"] as const;
type Theme = (typeof themes)[number];
const ThemeContext = createContext<{
  theme: Theme;
  setTheme: (t: Theme) => void;
} | null>(null);

export function ThemeProvider({ children }: { children: ReactNode }) {
  const [theme, setTheme] = useState<Theme>(() => {
    try {
      return (
        themes.find((t) => t === localStorage.getItem("threadkeep.theme")) ??
        "system"
      );
    } catch {
      return "system";
    }
  });
  useEffect(() => {
    const match = matchMedia("(prefers-color-scheme: dark)");
    function apply() {
      const dark = theme === "system" ? match.matches : theme === "dark";
      document.body.dataset.theme = dark ? "dark" : "light";
      document.documentElement.style.colorScheme = dark ? "dark" : "light";
    }
    try {
      localStorage.setItem("threadkeep.theme", theme);
    } catch {
      // The preference still works in this window without storage.
    }
    apply();
    match.addEventListener("change", apply);
    return () => match.removeEventListener("change", apply);
  }, [theme]);
  return (
    <ThemeContext.Provider value={{ theme, setTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}

export function ThemeButton() {
  const context = useContext(ThemeContext);
  if (!context) throw new Error("Missing ThemeProvider");
  const { theme, setTheme } = context;
  const Icon = theme === "dark" ? Moon : theme === "light" ? Sun : Monitor;
  const next = themes[(themes.indexOf(theme) + 1) % themes.length];
  const title = `Theme: ${theme}. Switch to ${next}`;
  return (
    <Button
      variant="ghost"
      size="icon-compact"
      aria-label={title}
      title={title}
      onClick={() => setTheme(next)}
    >
      <Icon />
    </Button>
  );
}
