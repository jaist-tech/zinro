// Explicit opt-in smoke test against the locally configured real model.
import { chromium, expect } from "@playwright/test";
import { mkdir, writeFile } from "node:fs/promises";
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1488, height: 1056 } });
page.setDefaultTimeout(120000);
const errors = [];
page.on("pageerror", (e) => errors.push(e.message));
const started = Date.now();
try {
  await page.goto("http://127.0.0.1:7862");
  await page.locator("#start-open").click();
  await page.locator("#provider").selectOption("custom");
  await page.locator("#base-url").fill("http://127.0.0.1:8000/v1");
  await page.locator("#check-models").click();
  await expect(page.locator("#model-status")).toContainText("接続できました");
  await page.locator("#model-picker").selectOption("nemotron-3.5-lightning");
  await page.locator("#preferred-role").selectOption("占い師");
  await page.locator('[name="rounds"]').selectOption("1");
  await page.locator('[name="seed"]').fill("6");
  await page.locator("#begin-game").click();
  for (let i = 0; i < 12; i++) {
    await page.waitForFunction(() =>
      ["#finished-actions", "#speech-form", "#choice-form"].some(
        (id) => !document.querySelector(id).hidden,
      ),
    );
    if (await page.locator("#finished-actions").isVisible()) break;
    if (await page.locator("#speech-form").isVisible()) {
      await mkdir("../../docs/screenshots", { recursive: true });
      await page.screenshot({
        path: "../../docs/screenshots/real-discussion.png",
        fullPage: true,
      });
      await page
        .locator("#speech")
        .fill(
          "私は占い師です。夜に得た情報をもとに、皆さんの主張に矛盾がないか確認したいです。自分の役職と夜の行動を順番に教えてください。",
        );
      await page.locator("#speech-form button[type=submit]").click();
    } else {
      await page.locator("#choices label").first().click();
      await page.locator("#confirm-choice").click();
    }
    await page.waitForTimeout(700);
  }
  await expect(page.locator(".result-message")).toBeVisible();
  await page.screenshot({
    path: "../../docs/screenshots/real-result.png",
    fullPage: true,
  });
  const state = await page.evaluate(() =>
    fetch("/api/state").then((r) => r.json()),
  );
  const report = {
    seconds: Math.round((Date.now() - started) / 1000),
    game_id: state.game_id,
    error: state.error,
    consoleErrors: errors,
    gameOver: state.events.find((e) => e.type === "GameOver"),
    speeches: state.events.filter((e) => e.type === "Speech").length,
  };
  await writeFile(
    "../../docs/real-smoke.json",
    JSON.stringify(report, null, 2),
  );
  console.log(JSON.stringify(report));
} finally {
  await browser.close();
}
