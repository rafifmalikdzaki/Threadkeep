import { randomUUID } from "node:crypto";
import { expect, test, type Page } from "@playwright/test";
import AxeBuilder from "@axe-core/playwright";

const api = "http://127.0.0.1:8000";
const button = (page: Page, name: string) =>
  page.getByRole("button", { name, exact: true }).first();
const tab = (page: Page, name: string) =>
  page.getByRole("tab", { name, exact: true });
const dialog = (page: Page) => page.getByRole("dialog");
const viewportCheck = async (page: Page) => {
  const overflow = await page.evaluate(() =>
    [
      document.documentElement,
      document.body,
      ...document.querySelectorAll(
        ".stage,.thread-view,.message-list,.tk-modal",
      ),
    ]
      .filter((el) => el.scrollWidth > el.clientWidth + 2)
      .map((e) => e.className),
  );
  expect(overflow).toEqual([]);
};

test.beforeEach(async ({ page, request }) => {
  const response = await request.get(api + "/v1/runtime/info");
  expect(response.ok()).toBeTruthy();
  const info = await response.json();
  expect(info.auth_mode).toBe("local_dev");
  expect(info.model_provider).toBe("fixture");
  expect(info.model_name).toBe("fixture-deterministic-v1");
  const tenant = "desktop-" + randomUUID();
  // Scope this run to a fresh tenant. All API responses, artifacts and streams are real.
  await page.route("**/v1/dev/token?*", (route) => {
    const url = new URL(route.request().url());
    url.searchParams.set("tenant_id", tenant);
    return route.continue({ url: url.toString() });
  });
  await page.goto("/");
  await expect(page.getByText("Run your first comparison")).toBeVisible();
});

async function start(page: Page, preset = "Regression") {
  await button(page, "New job").click();
  await expect(dialog(page)).toBeVisible();
  await button(page, preset).click();
  await button(page, "Start job").click();
  await expect(dialog(page)).toHaveCount(0);
}

test("an interrupted delivery requires a matching receipt and a verification note", async ({
  page,
}) => {
  await button(page, "New job").click();
  await page.getByText("Thread and delivery settings").click();
  await dialog(page).getByLabel("Delivery mode").selectOption("non_idempotent");
  await button(page, "Start job").click();
  await button(page, "Review request").click();
  await button(page, "Approve & send").click();
  await button(page, "Check receipt").click();
  const confirm = button(page, "Confirm delivery");
  await expect(confirm).toBeDisabled();
  await dialog(page).getByRole("radio").check();
  await expect(confirm).toBeDisabled();
  await dialog(page)
    .getByLabel("Verification note")
    .fill("Matched the destination, job, report, and receipt.");
  await confirm.click();
  await expect(page.locator(".stage-head .state")).toHaveText("Completed");
  await button(page, "Workspace").click();
  await dialog(page)
    .getByRole("button", { name: "Inbox", exact: true })
    .click();
  await expect(dialog(page).locator("details")).toHaveCount(1);
});

test("a question survives reload, preserves approval and links the reviewed evidence", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await start(page);
  await expect(button(page, "Review request")).toBeVisible();
  await expect(page.getByText("0.027 drop")).toBeVisible();
  const message = page.getByRole("textbox", { name: "Ask about this job" });
  await message.fill("Why did this trigger an alert?");
  await message.press("Enter");
  await expect(page.locator(".answer")).toContainText("0.007");
  await page.reload();
  await expect(page.locator(".answer")).toContainText("0.007");
  await expect(button(page, "Review request")).toBeVisible();
  await page.getByRole("button", { name: /Sources · r/ }).click();
  await expect(dialog(page)).toContainText("sha256:");
  await button(page, "View current evidence").click();
  await page.getByRole("button", { name: /Run comparison/ }).click();
  await expect(
    page.getByText("Verified against response digest"),
  ).toBeVisible();
  await tab(page, "Timeline").click();
  await expect(page.locator(".timeline li").first()).toBeVisible();
  await tab(page, "Thread").click();
  await page.setViewportSize({ width: 960, height: 640 });
  await button(page, "Review request").click();
  await expect(dialog(page)).toContainText("Payload digest");
  await dialog(page).getByRole("textbox").fill("Reviewed the exact drop.");
  await viewportCheck(page);
  await button(page, "Approve & send").click();
  await expect(page.locator(".stage-head .state")).toHaveText("Completed");
  await page.locator(".receipt-link").click();
  await expect(page.locator(".ledger")).toContainText("rcpt_");
  await button(page, "Retry job").click();
  await dialog(page).getByRole("button", { name: "Retry job" }).click();
  await expect(page.locator(".nav-item")).toHaveCount(2);
  await expect(page.locator(".stage-head .state")).toHaveText("Completed");
  await tab(page, "Evidence").click();
  await expect(
    page.locator(".data-row").filter({ hasText: "Parent" }),
  ).toBeVisible();
  await button(page, "Workspace").click();
  await dialog(page)
    .getByRole("button", { name: "Inbox", exact: true })
    .click();
  await expect(dialog(page).locator("details")).toHaveCount(1);
  expect(errors).toEqual([]);
});

test("a draft requires an explicit start, supports follow-up, rename, and delete", async ({
  page,
}) => {
  await button(page, "New chat").click();
  await button(page, "Draft a comparison").click();
  const input = page.getByRole("textbox", { name: "Job prompt" });
  await input.press("Shift+Enter");
  await expect(input).toHaveValue(/\n/);
  await button(page, "Send message").click();
  await button(page, "Review draft").click();
  await expect(dialog(page).getByLabel("baseline score")).toHaveValue("0.792");
  await expect(dialog(page).getByLabel("candidate score")).toHaveValue("0.765");
  await button(page, "Cancel").click();
  await tab(page, "Jobs").click();
  await expect(page.getByText("No jobs yet")).toBeVisible();
  await button(page, "Rename chat").click();
  await dialog(page).getByRole("textbox").fill("Study notes");
  await button(page, "Save").click();
  await expect(
    page.getByRole("heading", { name: "Study notes" }),
  ).toBeVisible();
  const composer = page.getByRole("textbox", { name: "Message", exact: true });
  await composer.fill("What can I do here?");
  await button(page, "Send message").click();
  await expect(page.locator(".answer")).toHaveCount(2);
  await button(page, "Review draft").click();
  await button(page, "Start job").click();
  await expect(button(page, "Review request")).toBeVisible();
  await button(page, "Review request").click();
  await button(page, "Decline").click();
  await expect(page.locator(".stage-head .state")).toHaveText("Completed");
  await expect(page.getByText(/Delivery declined/)).toBeVisible();
  await tab(page, "Chats").click();
  await page.getByRole("button", { name: /Study notes/ }).click();
  await button(page, "Delete chat").click();
  await dialog(page).getByRole("button", { name: "Delete chat" }).click();
  await expect(page.getByText("No saved conversations")).toBeVisible();
});

test("missing data, matched thresholds, dark theme and narrow layouts", async ({
  page,
}) => {
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 960, height: 640 });
  await expect(page.locator("body")).toHaveAttribute("data-theme", "dark");
  await start(page, "Missing metric");
  await button(page, "Add input").click();
  await dialog(page).getByLabel("Candidate macro-F1").fill("0.772");
  await button(page, "Resume job").click();
  await expect(button(page, "Review request")).toBeVisible();
  await expect(page.getByText("0.020 drop")).toBeVisible();
  await viewportCheck(page);
  await page.setViewportSize({ width: 390, height: 780 });
  await viewportCheck(page);
  await button(page, "Navigation").click();
  await expect(button(page, "Workspace")).toBeVisible();
  await page.keyboard.press("Escape");
  await button(page, "Review request").click();
  await viewportCheck(page);
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await button(page, "Cancel job").click();
  await dialog(page).getByRole("button", { name: "Cancel job" }).click();
  await expect(page.locator(".stage-head .state")).toHaveText("Cancelled");
});

test("the empty state and selected job have accessible names and contrast", async ({
  page,
}) => {
  async function check() {
    const results = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();
    expect(
      results.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
    ).toEqual([]);
  }
  await check();
  await start(page, "Below threshold");
  await expect(page.locator(".stage-head .state")).toHaveText("Completed");
  await check();
  await page.emulateMedia({ colorScheme: "dark" });
  await check();
});

test("general chat uses a consented model, reads text, keeps history and stops late replies", async ({
  page,
}) => {
  const external: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).hostname === "offline.invalid")
      external.push(request.url());
  });
  await button(page, "New chat").click();
  await page.getByLabel("Chat model").selectOption("openai-compatible");
  const composer = page.getByRole("textbox", { name: "Message", exact: true });
  await composer.fill("Show this number in Python.");
  await page.getByLabel("Choose text file").setInputFiles({
    name: "notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("forty-two"),
  });
  await expect(composer).toHaveValue(/notes\.txt\nforty-two/);
  await button(page, "Send message").click();
  await expect(dialog(page)).toContainText("provider charges");
  await dialog(page).getByRole("button", { name: "Cancel" }).click();
  await expect(page.locator(".answer")).toHaveCount(0);
  await button(page, "Send message").click();
  await dialog(page).getByRole("button", { name: "Send message" }).click();
  await expect(page.locator(".answer pre")).toContainText("print(42)");
  await expect(page.locator(".answer img")).toHaveCount(0);
  expect(external).toEqual([]);
  await composer.fill("What did my example do?");
  await button(page, "Open in Sandbox").click();
  const output = page.getByRole("region", { name: "Console output" });
  await expect(output).toContainText("Ready to run");
  await expect(page.getByRole("textbox", { name: "Code editor" })).toHaveText(
    "print(42)",
  );
  await button(page, "Run").click();
  await expect(output).toHaveText("42");
  await button(page, "Back to workspace").click();
  await expect(composer).toHaveValue("What did my example do?");
  await composer.press("Enter");
  // Opening a saved conversation may ask for consent again.
  const consent = dialog(page).getByRole("button", { name: "Send message" });
  await expect(consent.or(page.locator(".answer").nth(1))).toBeVisible();
  if (await consent.isVisible()) await consent.click();
  await expect(page.locator(".answer").nth(1)).toContainText("prints 42");
  await composer.fill("Wait for cancellation");
  await composer.press("Enter");
  await button(page, "Stop reply").click();
  await expect(page.getByText(/Reply stopped/)).toBeVisible();
  // The loopback test provider takes 2s to reply. Reopen the conversation
  // after that response would have arrived to check the stored final state.
  await page.waitForTimeout(2100);
  await page.reload();
  await expect(page.getByText(/Reply stopped/)).toBeVisible();
  await expect(page.locator(".answer")).toHaveCount(2);
});

test("a paused job switches to Gemini and falls back once to Mistral with fresh consent", async ({
  page,
}) => {
  await button(page, "New job").click();
  const select = dialog(page).getByRole("combobox", {
    name: "Decision model",
    exact: true,
  });
  const fallback = dialog(page).getByRole("combobox", {
    name: "Fallback model",
    exact: true,
  });
  const consent = dialog(page).getByRole("checkbox", {
    name: /Allow paid requests/,
  });
  await expect(select).toHaveValue("fixture");
  await expect(fallback).toBeDisabled();
  await button(page, "Missing metric").click();
  await select.selectOption("mistral-nano");
  await expect(button(page, "Start job")).toBeDisabled();
  await consent.check();
  await fallback.selectOption("gemini");
  await expect(consent).not.toBeChecked();
  await expect(dialog(page)).toContainText("Mistral and Google");
  await consent.check();
  await button(page, "Start job").click();
  await expect(button(page, "Add input")).toBeVisible();
  await button(page, "Change decision model").click();
  await expect(select).toHaveValue("mistral-nano");
  await select.selectOption("gemini");
  await expect(fallback).toHaveValue("");
  await fallback.selectOption("mistral-flash");
  await expect(dialog(page)).toContainText("Google and Mistral");
  await expect(button(page, "Save route")).toBeDisabled();
  await expect(
    dialog(page).getByRole("checkbox", { name: /Economy/ }),
  ).toBeChecked();
  await consent.check();
  await dialog(page)
    .getByRole("checkbox", { name: "Use shared memory" })
    .check();
  await expect(consent).not.toBeChecked();
  await expect(dialog(page)).toContainText("relevant shared notes");
  await consent.check();
  const accessibility = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    accessibility.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
  ).toEqual([]);
  await page.setViewportSize({ width: 390, height: 780 });
  await viewportCheck(page);
  await button(page, "Save route").click();
  await expect(dialog(page)).toHaveCount(0);
  await page.setViewportSize({ width: 1320, height: 860 });
  await page.reload();
  await button(page, "Add input").click();
  await dialog(page).getByLabel("Candidate macro-F1").fill("0.765");
  await button(page, "Resume job").click();
  await expect(button(page, "Review request")).toBeVisible();
  await tab(page, "Evidence").click();
  await expect(page.locator(".job-route")).toContainText("Gemini 3 Flash");
  await expect(page.locator(".job-route")).toContainText("Mistral 5 Flash");
  await expect(page.locator(".attempt-row")).toHaveCount(2);
  await expect(page.locator(".attempt-row").first()).toContainText(/Rejected/i);
  await expect(page.locator(".attempt-row").last()).toContainText(/Accepted/i);
  await expect(page.getByText(/1 resolved locally/)).toBeVisible();
  await tab(page, "Timeline").click();
  await expect(page.locator(".timeline")).toContainText("Next decision");
  await tab(page, "Thread").click();
  await button(page, "Review request").click();
  await button(page, "Decline").click();
  await expect(page.locator(".stage-head .state")).toHaveText("Completed");
  await button(page, "Retry job").click();
  await expect(select).toHaveValue("gemini");
  await expect(fallback).toHaveValue("mistral-flash");
  await expect(consent).not.toBeChecked();
  await select.selectOption("fixture");
  await dialog(page).getByRole("button", { name: "Retry job" }).click();
  await expect(page.locator(".nav-item")).toHaveCount(2);
  await expect(button(page, "Add input")).toBeVisible();
});

test("private notes persist across chats and recall requires a fresh opt-in", async ({
  page,
}) => {
  const entry = "My favourite colour is blue.";
  const note = dialog(page).getByRole("textbox", { name: "Note", exact: true });
  const composer = page.getByRole("textbox", { name: "Message", exact: true });
  const memory = button(page, "Use memory");
  await button(page, "New chat").click();
  await composer.fill(entry);
  await composer.press("Enter");
  await expect(page.locator(".answer")).toBeVisible();
  await page.locator(".user-message").hover();
  await button(page, "Save message to memory").click();
  await expect(note).toHaveValue(entry);
  await expect(button(page, "Private")).toHaveAttribute("aria-pressed", "true");
  await button(page, "Save memory").click();
  await expect(page.getByText(/Private note saved/)).toBeVisible();
  await page.reload();
  await button(page, "New chat").click();
  await expect(memory).toHaveAttribute("aria-pressed", "false");
  await memory.click();
  await composer.fill("Which colour do I prefer?");
  await composer.press("Enter");
  await expect(page.locator(".answer").last()).toContainText(entry);
  await expect(page.locator(".memory-used").last()).toContainText(
    "1 saved note",
  );
  await expect(memory).toHaveAttribute("aria-pressed", "false");
  await composer.fill("Which colour do I prefer?");
  await composer.press("Enter");
  await expect(page.locator(".answer")).toHaveCount(2);
  await expect(page.locator(".answer").last()).not.toContainText(entry);

  await button(page, "Workspace").click();
  await dialog(page)
    .getByRole("button", { name: "Memory", exact: true })
    .click();
  await expect(dialog(page).locator(".note-item")).toContainText("Private");
  await button(page, "New note").click();
  await button(page, "Shared").click();
  await note.fill("Project reports should include the dataset revision.");
  await button(page, "Save memory").click();
  await expect(dialog(page).locator(".note-item")).toHaveCount(2);
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    axe.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
  ).toEqual([]);
  await page.setViewportSize({ width: 390, height: 780 });
  await viewportCheck(page);
  await dialog(page).getByLabel("Search memory").fill("colour");
  await dialog(page)
    .getByRole("button", { name: "Search", exact: true })
    .click();
  await expect(dialog(page).locator(".note-item")).toHaveCount(1);
  await dialog(page)
    .getByRole("button", { name: "Delete", exact: true })
    .click();
  await button(page, "Confirm deletion").click();
  await expect(dialog(page).getByText(/No matching notes/)).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await memory.click();
  await viewportCheck(page);
  await composer.fill("Which colour do I prefer?");
  await composer.press("Enter");
  await expect(page.locator(".answer").nth(2)).toContainText(
    "No matching saved notes",
  );
  await page.getByLabel("Chat model").selectOption("openai-compatible");
  await memory.click();
  await composer.fill("Which reports do I have?");
  await composer.press("Enter");
  await expect(dialog(page)).toContainText(
    "up to three matching private or shared notes",
  );
  await dialog(page).getByRole("button", { name: "Cancel" }).click();
  await button(page, "Draft job").click();
  await expect(memory).toHaveCount(0);
});

test("a review clarification follows the job across models and sees only shared memory", async ({
  page,
}) => {
  await button(page, "Workspace").click();
  await dialog(page)
    .getByRole("button", { name: "Memory", exact: true })
    .click();
  for (const shared of [false, true]) {
    await button(page, "New note").click();
    if (shared) await button(page, "Shared").click();
    await dialog(page)
      .getByRole("textbox", { name: "Note", exact: true })
      .fill(
        shared
          ? "Use tables in the release comparison."
          : "My private release comparison notes.",
      );
    await button(page, "Save memory").click();
    await expect(button(page, "New note")).toBeVisible();
  }
  await page.keyboard.press("Escape");
  await button(page, "New job").click();
  await button(page, "Regression").click();
  await dialog(page)
    .getByLabel("Objective")
    .fill("Check the release comparison");
  const primary = dialog(page).getByRole("combobox", {
    name: "Decision model",
    exact: true,
  });
  const allow = dialog(page).getByRole("checkbox", {
    name: /Allow paid requests/,
  });
  await primary.selectOption("mistral-nano");
  await allow.check();
  await button(page, "Start job").click();
  const question = "Which release should the reviewer check?";
  await expect(page.locator(".review-action")).toContainText(question);
  await button(page, "Change decision model").click();
  await primary.selectOption("gemini");
  await dialog(page)
    .getByRole("combobox", { name: "Fallback model", exact: true })
    .selectOption("mistral-flash");
  await dialog(page)
    .getByRole("checkbox", { name: "Use shared memory" })
    .check();
  await allow.check();
  await button(page, "Save route").click();
  await expect(dialog(page)).toHaveCount(0);
  await button(page, "Add input").click();
  await expect(dialog(page)).toContainText(question);
  await expect(button(page, "Resume job")).toBeDisabled();
  await dialog(page)
    .getByRole("textbox", { name: "Answer", exact: true })
    .fill("Use the December release.");
  await button(page, "Resume job").click();
  await expect(button(page, "Review request")).toBeVisible();
  await tab(page, "Evidence").click();
  await expect(page.locator(".attempt-row")).toHaveCount(3);
  await expect(page.locator(".job-route")).toContainText("Shared memory");
  const decision = page
    .locator("details.advanced")
    .filter({ hasText: "mistral-5-flash" })
    .last();
  await decision.locator("summary").click();
  await expect(decision).toContainText(/Saved notes used\s*1/);
});

test("reply sources teach private preferences across chats and respect deletion", async ({
  page,
}) => {
  const openMemory = async () => {
    await button(page, "Workspace").click();
    await dialog(page)
      .getByRole("button", { name: "Memory", exact: true })
      .click();
  };
  const ask = async () => {
    await button(page, "Use memory").click();
    const input = page.getByRole("textbox", { name: "Message", exact: true });
    await input.fill("What should the release report include?");
    await input.press("Enter");
  };
  const sources = dialog(page).locator(".reply-sources .note-item");
  const state = async (name: string) =>
    await expect(
      dialog(page).getByRole("button", { name, exact: true }).first(),
    ).toHaveAttribute("aria-pressed", "true");
  await openMemory();
  for (const [index, body] of [
    "Include the dataset revision in every release report.",
    "Show the baseline score beside the latest score in the release report.",
  ].entries()) {
    await button(page, "New note").click();
    if (index === 1) await button(page, "Shared").click();
    await dialog(page)
      .getByRole("textbox", { name: "Note", exact: true })
      .fill(body);
    await button(page, "Save memory").click();
    await expect(dialog(page).locator(".note-item")).toHaveCount(index + 1);
  }
  await page.keyboard.press("Escape");
  await button(page, "New chat").click();
  await ask();
  await button(page, "2 saved notes").click();
  await expect(sources).toHaveCount(2);
  const second = await sources.nth(1).locator(":scope > p").innerText();
  await sources
    .nth(1)
    .getByRole("button", { name: "Prefer", exact: true })
    .click();
  await expect(sources.nth(1)).toContainText("Preferred in my chats");
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    axe.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
  ).toEqual([]);
  await button(page, "Done").click();
  await page.reload();
  await button(page, "New chat").click();
  await ask();
  await button(page, "2 saved notes").click();
  await expect(sources.first().locator(":scope > p")).toHaveText(second);
  await state("Prefer");
  await page.emulateMedia({ colorScheme: "dark" });
  await expect(page.locator("body")).toHaveAttribute("data-theme", "dark");
  await page.setViewportSize({ width: 390, height: 780 });
  await viewportCheck(page);
  await sources
    .first()
    .getByRole("button", { name: "Hide", exact: true })
    .click();
  await expect(sources.first()).toContainText("Hidden from my chats");
  await page.keyboard.press("Escape");
  await expect(dialog(page)).toHaveCount(0);
  await ask();
  await expect(button(page, "1 saved note")).toBeVisible();
  await expect(page.locator(".answer").last()).not.toContainText(second);
  await page.setViewportSize({ width: 1260, height: 800 });
  await openMemory();
  const hidden = dialog(page).locator(".note-item").filter({ hasText: second });
  await expect(hidden).toContainText("Hidden from my chats");
  await hidden.getByRole("button", { name: "Auto", exact: true }).click();
  await expect(hidden).toContainText("Use when relevant");
  await hidden.getByRole("button", { name: "Delete", exact: true }).click();
  await button(page, "Confirm deletion").click();
  await expect(hidden).toHaveCount(0);
  await page.keyboard.press("Escape");
  await button(page, "2 saved notes").click();
  await expect(sources).toHaveCount(1);
  await expect(dialog(page)).toContainText("One note is no longer available");
  await expect(dialog(page)).not.toContainText(second);
});

test("opt-in recall distinguishes a missing quantity from a saved answer", async ({
  page,
}) => {
  const location = "The return shuttle leaves from the stone bridge.";
  const capacity = "The return shuttle seats 18 passengers.";
  const save = async (body: string) => {
    await button(page, "Workspace").click();
    await dialog(page)
      .getByRole("button", { name: "Memory", exact: true })
      .click();
    await button(page, "New note").click();
    await dialog(page)
      .getByRole("textbox", { name: "Note", exact: true })
      .fill(body);
    await button(page, "Save memory").click();
    await expect(dialog(page).getByText(body, { exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(dialog(page)).toHaveCount(0);
  };
  const ask = async (question: string) => {
    await button(page, "New chat").click();
    await button(page, "Use memory").click();
    const input = page.getByRole("textbox", { name: "Message", exact: true });
    await input.fill(question);
    await input.press("Enter");
    await expect(page.locator(".answer")).toBeVisible();
    return page.locator(".answer");
  };

  await save(location);
  const question = "How many seats are on the return shuttle?";
  const noAnswer = await ask(question);
  if (process.env.THREADKEEP_TEST_MEM0 === "1") {
    await expect(noAnswer).toContainText("No matching saved notes");
    await expect(noAnswer).not.toContainText(location);
    const informal = await ask("how many seats are on the return shuttle");
    await expect(informal).toContainText("No matching saved notes");
    await expect(informal).not.toContainText(location);
  }
  const place = await ask("Where does the return shuttle leave from?");
  await expect(place).toContainText(location);
  await save(capacity);
  const answer = await ask(question);
  await expect(answer).toContainText(capacity);
  if (process.env.THREADKEEP_TEST_MEM0 === "1") {
    await expect(answer).not.toContainText(location);
    await expect(button(page, "1 saved note")).toBeVisible();
  }
});

test("workspace shows held-out relevance and the configured policy", async ({
  page,
}) => {
  await button(page, "Workspace").click();
  await dialog(page)
    .getByRole("button", { name: "Memory", exact: true })
    .click();
  const results = dialog(page).locator(".recall-review");
  await expect(results).toContainText(
    process.env.THREADKEEP_TEST_MEM0 === "1"
      ? "In use"
      : "Eligible for activation",
  );
  await results.locator("summary").focus();
  await page.keyboard.press("Enter");
  await expect(results.locator(".recall-findings")).toBeVisible();
  await expect(results).toContainText("160 held-out synthetic questions");
  await expect(results).toContainText("118 fewer irrelevant notes");
  await expect(results).toContainText(
    "No useful matches lost across 752 wording variations.",
  );
  const table = results.getByRole("table", {
    name: "Retrieval on held-out questions",
  });
  await expect(table.getByRole("cell")).toHaveText([
    "122 / 128",
    "122 / 128",
    "303",
    "185",
    "1 / 48",
    "9 / 48",
    "28.71%",
    "39.74%",
    "24,067",
    "17,281",
  ]);
  await expect(results).toContainText("14/32 before · 32/32 after");
  await page.emulateMedia({ colorScheme: "dark" });
  await page.setViewportSize({ width: 390, height: 780 });
  await viewportCheck(page);
  const axe = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(
    axe.violations.map((v) => [v.id, v.nodes.map((n) => n.target)]),
  ).toEqual([]);
  await results.locator("summary").click();
  await expect(results.locator(".recall-findings")).toBeHidden();
});

test("a threshold experiment copies just three scores and preserves the job's pending approval", async ({
  page,
}) => {
  const workers: string[] = [];
  page.on("worker", (worker) => workers.push(worker.url()));
  await start(page, "At threshold");
  await expect(button(page, "Review request")).toBeVisible();
  const writes: string[] = [];
  page.on("request", (request) => {
    if (request.method() !== "GET" && request.url().includes("/v1/"))
      writes.push(request.method());
  });
  await button(page, "Explore in Sandbox").click();
  const output = page.getByRole("region", { name: "Console output" });
  await expect(output).toContainText("Ready to run");
  await expect(button(page, "Edit comparison.py")).toBeVisible();
  expect(workers).toEqual([]);
  await tab(page, "data.json").click();
  const data = page.getByRole("textbox", { name: "JSON input" });
  expect(JSON.parse(await data.innerText())).toEqual({
    baseline: "0.792",
    candidate: "0.772",
    threshold: "0.020",
  });
  await button(page, "Run").click();
  await expect(output).toContainText("Threshold reached");
  await data.click();
  await page.keyboard.press("Control+a");
  await page.keyboard.insertText(
    '{"baseline":"0.792","candidate":"0.773","threshold":"0.020"}',
  );
  await page.keyboard.press("Control+Enter");
  await expect(output).toContainText("Below threshold");
  await button(page, "Back to workspace").click();
  await expect(button(page, "Review request")).toBeVisible();
  await expect(page.getByText("0.020 drop")).toBeVisible();
  await button(page, "Sandbox").click();
  await expect(output).toContainText("Below threshold");
  await button(page, "Back to workspace").click();
  expect(writes).toEqual([]);
});
