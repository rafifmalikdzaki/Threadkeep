import { StrictMode } from "react";
import { ThemeProvider } from "../ui";
import { createRoot } from "react-dom/client";
import { TahoeProvider } from "tahoeui/source/system/provider";
import "@fontsource-variable/instrument-sans";
import "../tahoe.css";
import "../styles.css";
import Sandbox from "./Sandbox";
import { scoreDraft } from "./comparison";
import { examples, queueDraft } from "./examples";
import type { Launch } from "./session";

// Links select bundled examples. Never accept code or arbitrary input from a URL.
// A linked draft, like an import from a job, waits for an explicit Run.
function fromLink(hash: string): Launch {
  if (hash === "#comparison")
    return { draft: scoreDraft("0.792", "0.765", "0.020") };
  const queue = /^#queue\/([1-8])$/.exec(hash);
  if (queue) return { draft: queueDraft(Number(queue[1])) };
  return {
    draft: examples.find(({ draft }) => "#" + draft.name === hash)?.draft,
  };
}

const launch = fromLink(window.location.hash);
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TahoeProvider>
      <ThemeProvider>
        <Sandbox launch={launch} visible />
      </ThemeProvider>
    </TahoeProvider>
  </StrictMode>,
);
