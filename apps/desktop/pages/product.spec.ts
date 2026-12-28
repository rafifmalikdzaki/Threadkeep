import { execFileSync } from "node:child_process";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

async function checkLayout(page: Page) {
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth - innerWidth,
    ),
  ).toBeLessThanOrEqual(1);
}

async function checkAccessibility(page: Page) {
  const { violations } = await new AxeBuilder({ page })
    .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
    .analyze();
  expect(violations.map((v) => [v.id, v.nodes.map((n) => n.target)])).toEqual(
    [],
  );
}

test("the main page stays local and lightweight until a visitor opens a sandbox", async ({
  page,
  baseURL,
}) => {
  const errors: string[] = [];
  const requests: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("response", (r) => {
    if (r.status() >= 400) errors.push(r.url());
  });
  page.on("request", (r) => requests.push(r.url()));
  await page.goto("./");
  const demo = page.locator(".work");
  await demo.getByRole("button", { name: "Approve" }).click();
  await expect(demo).toContainText("Delivered once");
  await expect(demo).toContainText("rcpt_bd2ddf6c");
  await demo.getByRole("button", { name: "Replay" }).click();
  await expect(demo).toContainText("Waiting for approval");

  for (const [width, scheme] of [
    [1360, "light"],
    [390, "dark"],
  ] as const) {
    await page.setViewportSize({ width, height: 840 });
    await page.emulateMedia({ colorScheme: scheme });
    await checkAccessibility(page);
    await checkLayout(page);
  }
  await page.locator("#menu").click();
  await expect(page.locator("#navigation")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.locator("#menu")).toBeFocused();
  await page.locator("#menu").click();
  await page.locator('#navigation a[href="#sandbox"]').click();
  await expect(page.locator("#navigation")).toBeHidden();
  await expect(page).toHaveURL(baseURL + "#sandbox");
  for (const target of await page
    .locator('a[href^="#"]')
    .evaluateAll((links) => links.map((a) => a.getAttribute("href")!))) {
    await expect(page.locator(target)).toHaveCount(1);
  }
  await page
    .locator("details")
    .evaluateAll((items) => items.forEach((el) => el.setAttribute("open", "")));
  await page.locator("[data-arch-tab=cost]").click();
  for (const width of [1440, 1024, 981, 816, 768, 390, 320]) {
    await page.setViewportSize({ width, height: 780 });
    await checkLayout(page);
  }
  for (const size of [20, 32]) {
    await page.evaluate((n) => {
      document.documentElement.style.fontSize = n + "px";
    }, size);
    await checkLayout(page);
  }
  expect(
    requests.filter(
      (url) =>
        !url.startsWith(baseURL!) || /\.wasm|\/sandbox\/|\.zip/.test(url),
    ),
  ).toEqual([]);
  expect(errors).toEqual([]);
});

test("each desktop screen has light and dark previews and a keyboard-accessible full image", async ({
  page,
}) => {
  await page.goto("./");
  const views = page.locator("[data-preview]");
  await expect(views).toHaveCount(6);
  for (const choice of await views.all()) {
    await choice.click();
    const name = await choice.getAttribute("data-preview");
    for (const mode of ["dark", "light"]) {
      await page.locator(`[data-theme=${mode}]`).click();
      const img = page.locator("#screen");
      const src = `assets/${name}-${mode}.png`;
      await expect(img).toHaveAttribute("src", src);
      await expect(page.locator("#screen-link")).toHaveAttribute("href", src);
      await img.evaluate((node: HTMLImageElement) => node.decode());
      await expect(img).toHaveJSProperty("naturalWidth", 1320);
    }
  }
  const expand = page.getByRole("button", { name: "Full size" });
  await expand.click();
  await expect(page.getByRole("dialog")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Close preview" }),
  ).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(expand).toBeFocused();
});

test("loss of a response ends with one item and the right evidence on either route", async ({
  page,
}) => {
  await page.goto("./");
  const next = page.locator("#sim-next");
  for (const [mode, lost, length, receipt] of [
    ["idempotent", 5, 7, "rcpt_bd2ddf6c"],
    ["non_idempotent", 3, 5, "rcpt_verified_manual"],
  ] as const) {
    await page.locator(`[data-sim-mode=${mode}]`).click();
    const events = page.locator("#sim-timeline button");
    await expect(events).toHaveCount(length);
    for (let n = 1; n <= length; n++) {
      if (n > 1) await next.click();
      await expect(events.nth(n - 1)).toHaveAttribute("aria-current", "step");
      await expect(page.locator("#sim-inbox")).toHaveText(n < lost ? "0" : "1");
      if (n === lost) {
        const lookup = mode === "idempotent";
        await expect(page.locator("#sim-receipt")).toHaveText(
          lookup ? "response lost" : "unknown",
        );
        await expect(page.locator("#sim-payload")).toContainText(
          lookup ? "response_received" : "blind_retry_blocked",
        );
      }
    }
    await expect(page.locator("#sim-receipt")).toHaveText(receipt);
    await expect(page.locator("#sim-status")).toHaveText("completed");
    await page.locator("#sim-previous").click();
    await expect(events.nth(length - 2)).toHaveAttribute(
      "aria-current",
      "step",
    );
    await page.locator("#sim-reset").click();
    await expect(page.locator("#sim-inbox")).toHaveText("0");
  }
});

test("the queue preview matches the JavaScript run and the portable download is complete", async ({
  page,
}) => {
  await page.goto("./");
  const slider = page.getByRole("slider", { name: /Workers/ });
  await slider.press("ArrowLeft");
  await expect(page.locator("#queue-peak")).toHaveText("Peak queue · 21");
  const popup = page.waitForEvent("popup");
  await page.locator("#queue-link").click();
  const editor = await popup;
  await expect(editor.locator(".sb-status")).toContainText("Ready");
  await editor.getByRole("button", { name: /^Run/ }).first().click();
  await expect(
    editor.getByRole("region", { name: "Console output" }),
  ).toContainText("Peak queue 21");
  await editor.close();
  const download = page.waitForEvent("download");
  await page.locator("a[download]").click();
  const archive = await download;
  expect(archive.suggestedFilename()).toBe("Threadkeep-Sandbox.zip");
  const files = execFileSync("unzip", ["-Z1", await archive.path()], {
    encoding: "utf8",
  });
  expect(files).toContain("Threadkeep-Sandbox/run.py");
  expect(files).toContain("Threadkeep-Sandbox/sandbox-dist/sandbox.html");
  expect(files).toContain("licenses/threadkeep.txt");
  expect(files).toContain(".wasm");
});

test("the memory review and instructions use the advertised data and commands", async ({
  page,
  context,
}) => {
  await page.goto("./");
  await page.locator('a[href="retrieval.html"]').click();
  await expect(page.locator("#count")).toHaveText("160 of 160 questions");
  await page.locator("#issue").selectOption("false");
  await expect(page.locator("#count")).toHaveText("39 of 160 questions");
  await page.locator(".brand").click();
  await expect(page.locator("#memory")).toBeInViewport();
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  for (const key of ["sandbox", "desktop", "demo"]) {
    await page.locator(`[data-setup-tab=${key}]`).click();
    await page.locator(`[data-copy-target=qs-${key}]`).click();
    await expect(page.locator("#copy-status")).toHaveText("Commands copied.");
    const text = await page.evaluate(() => navigator.clipboard.readText());
    expect(text).toEqual(await page.locator("#qs-" + key).textContent());
    expect(text).toContain("./scripts/" + key);
  }
});
