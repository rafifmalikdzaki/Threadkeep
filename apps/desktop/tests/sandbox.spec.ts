import { readFile } from "node:fs/promises";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true });
const tab = (page: Page, name: string) =>
  page.getByRole("tab", { name, exact: true });
const log = (page: Page) =>
  page.getByRole("region", { name: "Console output" });
const state = (page: Page) => page.locator(".sb-status");
const editor = (page: Page) =>
  page.getByRole("textbox", { name: "Code editor" });

async function replace(page: Page, value: string, data = false) {
  const target = data
    ? page.getByRole("textbox", { name: "JSON input" })
    : editor(page);
  await target.click();
  await page.keyboard.press("Control+a");
  await page.keyboard.insertText(value);
}
async function execute(page: Page, code: string, status = "Completed") {
  await replace(page, code);
  await page.keyboard.press("Control+Enter");
  await expect(state(page)).toContainText(status);
  await expect(page.locator(".sb-stale")).toHaveCount(0);
}
async function open(page: Page) {
  await page.goto("/sandbox.html");
  await expect(log(page)).toContainText("Processed 96 samples");
}
async function checkAppearance(page: Page) {
  const audit = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    audit.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
  ).toEqual([]);
  const overflow = await page.evaluate(() =>
    [
      document.documentElement,
      ...document.querySelectorAll(
        ".sb-stage,.sb-surface,.sb-pane-head,.sb-top,.sb-foot,.sb-output",
      ),
    ]
      .filter((el) => el.scrollWidth > el.clientWidth + 2)
      .map((el) => el.className),
  );
  expect(overflow).toEqual([]);
}

test("bundled examples use real local engines, accessible charts, sortable tables and JSON", async ({
  page,
}) => {
  const unexpected: string[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (
      url.host !== "127.0.0.1:1420" ||
      request.method() !== "GET" ||
      url.pathname.startsWith("/v1/")
    )
      unexpected.push(url.pathname);
  });
  await open(page);
  const plot = page.getByRole("slider");
  await plot.press("Home");
  await expect(plot).toHaveAttribute(
    "aria-valuetext",
    /Step 0, Raw 40, Smoothed 40/,
  );
  await plot.press("End");
  await expect(plot).toHaveAttribute(
    "aria-valuetext",
    /Step 95, Raw 19.98, Smoothed 22.48/,
  );
  await page.getByTitle("Raw", { exact: true }).click();
  await expect(page.getByTitle("Smoothed", { exact: true })).toBeDisabled();
  await button(page, "Bar chart").click();
  await expect(button(page, "Bar chart")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  await tab(page, "Table").click();
  await expect(page.getByText("1–40 of 96 rows")).toBeVisible();
  await button(page, "Next rows").click();
  await expect(page.getByText("41–80 of 96 rows")).toBeVisible();
  await button(page, "Step").click();
  await button(page, "Step").click();
  await expect(page.getByRole("cell").first()).toHaveText("95");
  await tab(page, "JSON").click();
  await expect(page.getByLabel("Result value")).toContainText(
    '"Smoothed": 22.48',
  );
  const divider = page.getByRole("separator", { name: "Editor width" });
  await divider.press("Home");
  await expect(divider).toHaveAttribute("aria-valuenow", "36");
  await divider.press("Enter");
  await expect(divider).toHaveAttribute("aria-valuenow", "51");
  await button(page, "Collapse console").click();
  await expect(log(page)).toHaveCount(0);
  await button(page, "Expand console").click();
  for (const [example, expected] of [
    ["retrieval.py", "Chat · 22.01% to 33.33%"],
    ["backoff.js", "Maximum delay 45 seconds"],
    ["queue.js", "Peak queue"],
  ]) {
    await page.getByTitle("Open and run " + example).click();
    await expect(log(page)).toContainText(expected);
    await expect(page.getByRole("slider")).toBeVisible();
  }
  expect(unexpected).toEqual([]);
});

test("code and JSON edits keep their own undo stacks and restore as an unexecuted copy", async ({
  page,
}) => {
  await open(page);
  await replace(page, 'print(data["answer"])');
  await expect(page.getByText("Earlier output. Run to update.")).toBeVisible();
  await tab(page, "data.json").click();
  await replace(page, '{"answer":', true);
  await button(page, "Run").click();
  await expect(log(page)).toContainText("Check data.json");
  await replace(page, '{"answer": 137}', true);
  await button(page, "Format JSON").click();
  await tab(page, "Code").click();
  await expect(editor(page)).toHaveText('print(data["answer"])');
  await editor(page).press("Control+z");
  await expect(editor(page)).toContainText("from statistics import mean");
  await editor(page).press("Control+Shift+z");
  await button(page, "Run").click();
  await expect(log(page)).toHaveText("137");
  await execute(page, "print(205)");
  await expect(log(page)).toHaveText("205");
  await page
    .getByRole("button", { name: /Review signal\.py.*Completed/ })
    .nth(1)
    .click();
  await button(page, "Restore as copy").click();
  await expect(button(page, "Edit signal-2.py")).toBeVisible();
  await expect(log(page)).toContainText("Ready to run");
  await button(page, "Run").click();
  await expect(log(page)).toHaveText("137");
  await button(page, "signal.py").click();
  await expect(log(page)).toHaveText("205");
});

test("new projects round trip only buffers, reject oversized files and keep untrusted output inert", async ({
  page,
}) => {
  await open(page);
  await button(page, "New script").click();
  const dialog = page.getByRole("dialog");
  await dialog.getByLabel("File name").fill("../check");
  await dialog.getByLabel("Language").selectOption("javascript");
  await button(page, "Create script").click();
  const source = "console.log(data.title); [3, 7, 11]";
  const input = JSON.stringify({
    title: '<img src="https://offline.invalid/image" />',
  });
  await replace(page, source);
  await tab(page, "data.json").click();
  await page.getByLabel("JSON data file").setInputFiles({
    name: "values.json",
    mimeType: "application/json",
    buffer: Buffer.from(input),
  });
  await expect(page.getByRole("textbox", { name: "JSON input" })).toHaveText(
    input,
  );
  await button(page, "Save a copy").click();
  const filePromise = page.waitForEvent("download");
  await dialog.getByRole("button", { name: /Project/ }).click();
  const file = await filePromise;
  expect(file.suggestedFilename()).toBe("check.threadkeep.json");
  const bytes = await readFile(await file.path());
  expect(JSON.parse(bytes.toString())).toEqual({
    format: "threadkeep.sandbox.v1",
    name: "check",
    language: "javascript",
    source,
    input,
  });
  const upload = page.getByLabel("Script or project file");
  await upload.setInputFiles({
    name: "oversize.py",
    mimeType: "text/plain",
    buffer: Buffer.alloc(32769, 49),
  });
  await expect(page.getByRole("alert")).toContainText("32 KiB");
  await upload.setInputFiles({
    name: file.suggestedFilename(),
    mimeType: "application/json",
    buffer: bytes,
  });
  await expect(button(page, "Edit check-2.js")).toBeVisible();
  await expect(log(page)).toContainText("Ready to run");
  await button(page, "Run").click();
  await expect(log(page)).toHaveText(JSON.parse(input).title);
  await expect(log(page).locator("img")).toHaveCount(0);
  const dataPromise = page.waitForEvent("download");
  await button(page, "Download result").click();
  expect(
    JSON.parse(await readFile(await (await dataPromise).path(), "utf-8")),
  ).toEqual([3, 7, 11]);
  await page.reload();
  await expect(log(page)).toContainText("Processed 96");
  await expect(page.getByText("check.js")).toHaveCount(0);
  expect(
    await page.evaluate(() => [
      Object.keys(localStorage),
      Object.keys(sessionStorage),
    ]),
  ).toEqual([["threadkeep.theme"], []]);
});

test("guest APIs have no browser or operating system bindings, and failures leave a clean interpreter", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await open(page);
  await execute(page, 'import os\nos.getenv("HOME")', "Failed");
  await expect(log(page)).toContainText("not supported");
  await button(page, "Go to line 2").click();
  await expect(editor(page)).toBeFocused();
  await expect(page.locator(".sb-cursor")).toContainText("Ln 2");
  await execute(page, "import socket", "Failed");
  await expect(log(page)).toContainText("No module named");
  await execute(page, "[1]*5000000", "Limit reached");
  await expect(log(page)).toContainText("MemoryError");
  await execute(page, 'print("x" * 50000)', "Limit reached");
  await expect(log(page)).toContainText("48 KiB");
  await execute(page, 'print("new worker")');
  await expect(log(page)).toHaveText("new worker");
  await page.getByLabel("Runtime language").selectOption("javascript");
  await execute(
    page,
    "[typeof fetch,typeof window,typeof __TAURI_INTERNALS__,typeof process,typeof postMessage,typeof localStorage,typeof XMLHttpRequest,typeof WebSocket]",
  );
  await tab(page, "JSON").click();
  expect(JSON.parse(await page.getByLabel("Result value").innerText())).toEqual(
    Array(8).fill("undefined"),
  );
  await execute(
    page,
    'console.log("before");\nthrow new Error("test failure")',
    "Failed",
  );
  await expect(log(page)).toContainText("before");
  await expect(button(page, "Go to line 2")).toBeVisible();
  await execute(page, 'console.log("a".repeat(50000))', "Limit reached");
  await expect(log(page)).toContainText("48 KiB");
  await execute(page, "const item={};item.self=item;item", "Failed");
  await expect(log(page)).toContainText("circular");
  await execute(page, "typeof item");
  await expect(page.getByLabel("Result value")).toHaveText('"undefined"');
  expect(errors).toEqual([]);
});

for (const [language, loop, print] of [
  ["python", 'print("starting")\nwhile True:\n    pass', "print(42)"],
  ["javascript", 'console.log("starting"); while (true) {}', "console.log(42)"],
]) {
  test(
    language + " stops on demand or deadline and permits the next run",
    async ({ page }) => {
      await open(page);
      await page.getByLabel("Runtime language").selectOption(language);
      await replace(page, loop);
      await button(page, "Run").click();
      await expect(state(page)).toContainText("Running");
      await button(page, "Stop").click();
      await expect(state(page)).toContainText("Stopped");
      await button(page, "Run").click();
      await expect(state(page)).toContainText("Timed out");
      await expect(log(page)).toContainText(/3 seconds|time limit|interrupted/);
      await execute(page, print);
      await expect(log(page)).toHaveText("42");
    },
  );
}

test("the editor, results and mobile drawer remain accessible in both themes", async ({
  page,
}) => {
  await open(page);
  await checkAppearance(page);
  await page.emulateMedia({ colorScheme: "dark" });
  await checkAppearance(page);
  await page.setViewportSize({ width: 960, height: 640 });
  await checkAppearance(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await button(page, "Open file list").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await page.getByTitle("Open and run queue.js").click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(log(page)).toContainText("Peak queue");
  await checkAppearance(page);
  await tab(page, "data.json").click();
  await page.setViewportSize({ width: 320, height: 640 });
  await checkAppearance(page);
  await tab(page, "Code").click();
  await button(page, "Run").click();
  await expect(tab(page, "Output")).toHaveAttribute("aria-selected", "true");
  await expect(log(page)).toContainText("Peak queue");
  await checkAppearance(page);
});

test("a disconnected workspace can enter, leave and resume a local sandbox", async ({
  page,
}) => {
  await page.route("**/v1/**", (route) => route.abort());
  await page.goto("/");
  await button(page, "Open sandbox offline").click();
  await expect(log(page)).toContainText("Processed 96");
  await replace(page, "print(2027)");
  await button(page, "Back to workspace").click();
  await expect(button(page, "Open sandbox offline")).toBeFocused();
  await button(page, "Open sandbox offline").click();
  await expect(editor(page)).toHaveText("print(2027)");
  await button(page, "Run").click();
  await expect(log(page)).toHaveText("2027");
});
