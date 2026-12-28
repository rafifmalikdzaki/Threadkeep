import { defineConfig } from "@playwright/test";

const baseURL = "http://127.0.0.1:1435/Threadkeep/";

export default defineConfig({
  testDir: ".",
  outputDir: "../../../dist/pages-test-results",
  workers: 1,
  timeout: 40_000,
  expect: { timeout: 12_000 },
  use: {
    baseURL,
    viewport: { width: 1360, height: 880 },
    reducedMotion: "reduce",
    launchOptions: {
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
    },
  },
  webServer: {
    command:
      "exec python3 -m http.server 1435 --bind 127.0.0.1 --directory ../../../dist/pages",
    url: baseURL,
    stderr: "ignore",
  },
});
