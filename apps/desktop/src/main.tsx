import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { TahoeProvider } from "tahoeui/source/system/provider";
import "@fontsource-variable/instrument-sans";
import "./tahoe.css";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TahoeProvider>
      <App />
    </TahoeProvider>
  </StrictMode>,
);
