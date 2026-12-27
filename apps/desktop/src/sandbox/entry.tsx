import { StrictMode } from "react";
import { ThemeProvider } from "../ui";
import { createRoot } from "react-dom/client";
import { TahoeProvider } from "tahoeui/source/system/provider";
import "@fontsource-variable/instrument-sans";
import "../tahoe.css";
import "../styles.css";
import Sandbox from "./Sandbox";

const launch = {};
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TahoeProvider>
      <ThemeProvider>
        <Sandbox launch={launch} visible />
      </ThemeProvider>
    </TahoeProvider>
  </StrictMode>,
);
