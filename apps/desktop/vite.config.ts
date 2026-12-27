import { defineConfig } from "vite";
import { notices } from "./notices";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const { collect, publish } = notices();
  return {
    plugins: [
      react(),
      tailwindcss(),
      collect(),
      publish,
      {
        name: "sandbox-policy",
        apply: "build",
        transformIndexHtml(html, { filename }) {
          if (!filename.endsWith("sandbox.html")) return html;
          return [
            {
              tag: "meta",
              attrs: {
                "http-equiv": "Content-Security-Policy",
                content:
                  "default-src 'self'; style-src 'self' 'unsafe-inline'; worker-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'",
              },
              injectTo: "head-prepend",
            },
          ];
        },
      },
    ],
    // Keep the worker entry points and their WASM assets addressable in dev.
    optimizeDeps: {
      exclude: [
        "@pydantic/monty",
        "@jitl/quickjs-wasmfile-release-sync",
        "quickjs-emscripten-core",
      ],
    },
    worker: { format: "es", plugins: () => [collect()] },
    base: mode === "sandbox" ? "./" : "/",
    clearScreen: false,
    build: {
      outDir: mode === "sandbox" ? "sandbox-dist" : "dist",
      assetsInlineLimit: (path) =>
        /\.(?:wasm|woff2)$/.test(path) ? false : undefined,
      rollupOptions: {
        input:
          mode === "sandbox" ? "sandbox.html" : ["index.html", "sandbox.html"],
        output: {
          manualChunks(id) {
            if (id.includes("/node_modules/")) {
              if (id.includes("/@lezer/")) return "parsers";
              if (/\/(?:@codemirror|crelt|style-mod|w3c-keyname)\//.test(id))
                return "editor";
              if (/\/(motion(?:-dom|-utils)?|framer-motion)\//.test(id))
                return "tahoe";
              if (
                /\/(react|react-dom|scheduler)\//.test(id) &&
                !id.includes("@ui-sdk")
              )
                return "react";
              if (/\/(tahoeui|@ui-sdk|@invar-ui|tailwind-merge)\//.test(id))
                return "tahoe";
            }
          },
        },
      },
    },
    server: {
      port: 1420,
      strictPort: true,
      host: "127.0.0.1",
    },
  };
});
