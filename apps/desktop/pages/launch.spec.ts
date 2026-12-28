import { expect, test } from "@playwright/test";

test("only bundled examples can be opened from project links", async ({
  page,
}) => {
  for (const [hash, output] of [
    ["#comparison", "Macro-F1 drop  0.027"],
    ["#queue/3", "Peak queue 21"],
    ["#retrieval", "Job · 35.19% to 44.97%"],
    ["#backoff", "Maximum delay 45 seconds"],
  ]) {
    // A new document, as opened by the product page. Changing just the
    // fragment must never replace an existing editor session.
    await page.goto("./");
    await page.goto("sandbox/" + hash);
    const status = page.locator(".sb-status");
    await expect(status).toContainText("Ready");
    await page.getByRole("button", { name: /^Run/ }).first().click();
    await expect(status).toContainText("Completed");
    await expect(
      page.getByRole("region", { name: "Console output" }),
    ).toContainText(output);
  }

  for (const hash of ["", "#queue/9", "#queue/2?code=ignored"]) {
    await page.goto("./");
    await page.goto("sandbox/" + hash);
    await expect(
      page.getByRole("region", { name: "Console output" }),
    ).toContainText("Processed 96 samples");
  }
});
