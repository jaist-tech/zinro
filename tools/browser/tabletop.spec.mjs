import { test, expect } from "@playwright/test";
import { mkdir } from "node:fs/promises";
const evidence = "../../docs/screenshots";
async function start(page) {
  await page.goto("/");
  await page.locator("#start-open").click();
  await page.locator("#preferred-role").selectOption("占い師");
  await page.locator('[name="rounds"]').selectOption("1");
  await page.locator('[name="seed"]').fill("6");
  await page.locator("#begin-game").click();
  await expect(page.locator("#choice-form")).toBeVisible();
}
async function finish(page) {
  for (let i = 0; i < 15; i++) {
    await expect
      .poll(async () =>
        page.evaluate(() => ({
          done: !document.querySelector("#finished-actions").hidden,
          speech: !document.querySelector("#speech-form").hidden,
          choice: !document.querySelector("#choice-form").hidden,
        })),
      )
      .toMatchObject(expect.any(Object));
    await page.waitForFunction(() =>
      ["#finished-actions", "#speech-form", "#choice-form"].some(
        (id) => !document.querySelector(id).hidden,
      ),
    );
    if (await page.locator("#finished-actions").isVisible()) break;
    if (await page.locator("#speech-form").isVisible()) {
      await page
        .locator("#speech")
        .fill(
          "私は占い師です。見たカードについて、皆さんの発言を聞いてから説明します。",
        );
      await page.locator("#speech-form button[type=submit]").click();
    } else {
      await page.locator("#choices label").first().click();
      await page.locator("#confirm-choice").click();
    }
    await page.waitForTimeout(700);
  }
  await expect(page.locator(".result-message")).toBeVisible();
}

test("Japanese default: night, discussion, vote, reveal, history, no console errors", async ({
  page,
}) => {
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await mkdir(evidence, { recursive: true });
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute("lang", "ja");
  await expect(page.locator("#language")).toHaveValue("ja");
  await page.screenshot({
    path: `${evidence}/desktop-idle.png`,
    fullPage: true,
  });
  await start(page);
  await expect(page.locator("#confirm-choice")).toBeDisabled();
  await page.locator("#choices label").first().click();
  await page.locator("#confirm-choice").click();
  await expect(page.locator("#speech-form")).toBeVisible();
  await page.screenshot({
    path: `${evidence}/desktop-discussion.png`,
    fullPage: true,
  });
  await page
    .locator(".conversation")
    .screenshot({ path: `${evidence}/discussion-detail.png` });
  await page.locator("#hide-role").click();
  await expect(page.locator("#role-name")).toHaveText("カードを隠しています");
  await page.locator("#hide-role").click();
  await expect(page.locator("#role-name")).toHaveText("占い師");
  await expect(page.locator("#speech-form button[type=submit]")).toBeDisabled();
  await page.reload();
  await expect(page.locator("#speech-form")).toBeVisible();
  await finish(page);
  await page.screenshot({
    path: `${evidence}/desktop-result.png`,
    fullPage: true,
  });
  await expect(page.locator(".seat-status").first()).not.toHaveText("非公開");
  await page.locator("#history-open").click();
  await page.locator('[data-resume="false"]').first().click();
  await expect(page.locator("#history-detail")).toBeVisible();
  expect(errors).toEqual([]);
});

test("save, leave, resume and finish", async ({ page }) => {
  await start(page);
  await page.locator("#stop-game").click();
  await expect(page.locator("#confirm-dialog")).toBeVisible();
  await page.locator("#confirm-stop").click();
  await expect(page.locator("#finished-actions")).toBeVisible();
  await page.locator("#history-open").click();
  await page.locator('[data-resume="true"]').first().click();
  await expect(page.locator("#choice-form")).toBeVisible();
  await finish(page);
});

test("three locale dictionaries are complete; interface selection persists", async ({
  page,
}) => {
  await page.goto("/");
  const locales = await page.evaluate(async () => {
    const { dictionaries } = await import("/static/i18n.js");
    return Object.fromEntries(
      Object.entries(dictionaries).map(([k, v]) => [k, Object.keys(v).sort()]),
    );
  });
  expect(locales.zh).toEqual(locales.ja);
  expect(locales.en).toEqual(locales.ja);
  await page.locator("#language").selectOption("zh");
  await expect(page.locator("#start-open")).toContainText("入座");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("lang", "zh");
  await page.locator("#language").selectOption("en");
  await expect(page.locator("#start-open")).toContainText("Take your seat");
  await page.locator("#rules-open").click();
  await expect(page.locator("#rules-dialog")).toContainText("Receive a card");
  await page.keyboard.press("Escape");
  await page.locator("#settings-open").click();
  await expect(page.locator("#settings-title")).toHaveText("Game settings");
});

test("mobile controls, no horizontal overflow, complete game", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await start(page);
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  await page.screenshot({
    path: `${evidence}/mobile-night.png`,
    fullPage: true,
  });
  await finish(page);
  await page.screenshot({
    path: `${evidence}/mobile-result.png`,
    fullPage: true,
  });
  await page.locator("#language").selectOption("en");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  await page.setViewportSize({ width: 360, height: 780 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
});

test("connection failure is actionable and inputs are retained", async ({
  page,
}) => {
  await page.goto("/");
  await page.locator("#start-open").click();
  await page.locator("#base-url").fill("http://127.0.0.1:1");
  await page.locator("#check-models").click();
  await expect(page.locator("#model-status")).toContainText("接続できません");
  await expect(page.locator("#base-url")).toHaveValue("http://127.0.0.1:1");
});
