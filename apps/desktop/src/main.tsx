import { StrictMode } from "react";
import { ThemeProvider } from "./ui";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { TahoeProvider } from "tahoeui/source/system/provider";
import "@fontsource-variable/instrument-sans";
import "./tahoe.css";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <TahoeProvider>
      <ThemeProvider>
        <App />
      </ThemeProvider>
    </TahoeProvider>
  </StrictMode>,
);
