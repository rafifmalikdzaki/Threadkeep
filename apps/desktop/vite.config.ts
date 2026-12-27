import { defineConfig } from "vite";
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  clearScreen: false,
  build: {
    rollupOptions: {
      output: {
        manualChunks(id) {
          if (id.includes("/node_modules/")) {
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
});
