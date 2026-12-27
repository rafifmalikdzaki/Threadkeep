import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./tests",
  workers: 1,
  retries: 0,
  timeout: 40000,
  expect: { timeout: 12000 },
  use: {
    baseURL: "http://127.0.0.1:1420",
    viewport: { width: 1320, height: 860 },
    launchOptions: {
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH,
    },
    reducedMotion: "reduce",
  },
  webServer: [
    {
      command:
        "cd ../.. && exec uv run --locked python scripts/_desktop_fixture.py",
      url: "http://127.0.0.1:8000/readyz",
      gracefulShutdown: { signal: "SIGTERM", timeout: 15000 },
    },
    {
      command:
        "exec ./node_modules/.bin/vite preview --host 127.0.0.1 --port 1420 --strictPort",
      url: "http://127.0.0.1:1420",
      gracefulShutdown: { signal: "SIGTERM", timeout: 5000 },
    },
  ],
});
