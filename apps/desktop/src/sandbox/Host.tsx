import {
  createContext,
  lazy,
  Suspense,
  useContext,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { Busy, Modal } from "../ui";
import type { Draft } from "./contract";
import { checkSize } from "./files";
import type { Launch } from "./session";

const Sandbox = lazy(() => import("./Sandbox"));
const Context = createContext<{
  visible: boolean;
  open: (draft?: Draft) => void;
} | null>(null);

export function useSandbox() {
  const host = useContext(Context);
  if (!host) throw new Error("Missing SandboxHost");
  return host;
}

// Retain the workspace, including unsent messages and selection. Keep scripts
// in this window's session only. The host unmounts when the account changes.
export function SandboxHost({ children }: { children: ReactNode }) {
  const [launch, setLaunch] = useState<Launch>();
  const [visible, setVisible] = useState(false);
  const [error, setError] = useState("");
  const origin = useRef<HTMLElement | null>(null);

  function open(draft?: Draft) {
    try {
      if (draft) checkSize(draft);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Check the script size.");
      return;
    }
    origin.current =
      document.activeElement instanceof HTMLElement
        ? document.activeElement
        : null;
    setLaunch({ draft });
    setVisible(true);
  }

  useLayoutEffect(() => {
    if (!visible && origin.current) {
      origin.current.focus({ preventScroll: true });
      if (document.activeElement !== origin.current)
        document.querySelector<HTMLElement>(".menu-mobile")?.focus();
      origin.current = null;
    }
  }, [visible]);

  return (
    <Context.Provider value={{ visible, open }}>
      <div className="workspace-pages" hidden={visible} inert={visible}>
        {children}
      </div>
      {launch && (
        <Suspense
          fallback={
            <div className="splash">
              <Busy>Opening sandbox…</Busy>
            </div>
          }
        >
          <Sandbox
            launch={launch}
            visible={visible}
            close={() => setVisible(false)}
          />
        </Suspense>
      )}
      {error && (
        <Modal title="Couldn’t open this script" close={() => setError("")}>
          <p>{error}</p>
        </Modal>
      )}
    </Context.Provider>
  );
}
