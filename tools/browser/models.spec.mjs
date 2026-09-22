import { test, expect } from "@playwright/test";

test("Ollama loads automatically and explicit refresh preserves manual input", async ({
  page,
}) => {
  await page.route("**/api/models", (route) =>
    route.fulfill({ json: { models: ["alpha", "beta"] } }),
  );
  await page.goto("/");
  await page.locator("#settings-open").click();
  await expect(page.locator("#model-picker")).toHaveValue("alpha");
  await expect(page.locator("#manual-model-field")).toBeHidden();
  await expect(page.locator("#model-picker option")).toHaveText([
    "alpha",
    "beta",
    "手動入力…",
  ]);
  await page.locator("#model-picker").selectOption("");
  await page.locator("#model").fill("private-id");
  await page.locator("#check-models").click();
  await expect(page.locator("#check-models")).toBeEnabled();
  await expect(page.locator("#model")).toHaveValue("private-id");
});

test("API provider defaults to Gemini even when vLLM exists, switching back restores Ollama choices", async ({
  page,
}) => {
  await page.route("**/api/models", (route) => {
    const body = route.request().postDataJSON();
    return route.fulfill({
      json: {
        models:
          body.provider === "ollama"
            ? ["qwen3.8:27b", "other-ollama"]
            : ["nemotron-3.5-lightning"],
      },
    });
  });
  await page.goto("/");
  await page.locator("#settings-open").click();
  await expect(page.locator("#model-picker")).toHaveValue("qwen3.8:27b");
  await page.locator("#provider").selectOption("custom");
  await expect(page.locator("#model-picker")).toHaveValue(
    "gemini-3.5-flash-lite",
  );
  await expect(page.locator("#base-url")).toHaveValue(
    "https://generativelanguage.googleapis.com/v1beta/openai",
  );
  await page.locator("#provider").selectOption("ollama");
  await expect(page.locator("#model-picker")).toHaveValue("qwen3.8:27b");
  await expect(page.locator("#base-url")).toHaveValue("http://localhost:11434");
});

test("API defaults to Gemini without probing any API endpoint", async ({
  page,
}) => {
  const endpoints = [];
  await page.route("**/api/models", (route) => {
    const body = route.request().postDataJSON();
    endpoints.push(body.base_url);
    return route.fulfill(
      body.provider === "ollama"
        ? { json: { models: ["qwen3.8:27b"] } }
        : { status: 502, json: { detail: "connection_failed" } },
    );
  });
  await page.goto("/");
  await page.locator("#settings-open").click();
  await expect(page.locator("#model-picker")).toHaveValue("qwen3.8:27b");
  await page.locator("#provider").selectOption("custom");
  await expect(page.locator("#model-picker")).toHaveValue(
    "gemini-3.5-flash-lite",
  );
  await expect(page.locator("#base-url")).toHaveValue(
    "https://generativelanguage.googleapis.com/v1beta/openai",
  );
  await expect(page.locator("#model-status")).toContainText("Gemini");
  expect(endpoints).toEqual(["http://localhost:11434"]);
});

test("old model responses cannot overwrite a new provider", async ({
  page,
}) => {
  let release;
  const delay = new Promise((resolve) => (release = resolve));
  await page.route("**/api/models", async (route) => {
    if (route.request().postDataJSON().provider === "ollama") {
      await delay;
      return route.fulfill({ json: { models: ["stale-model"] } });
    }
    return route.fulfill({ json: { models: ["api-model"] } });
  });
  await page.goto("/");
  const request = page.waitForRequest("**/api/models");
  await page.locator("#settings-open").click();
  await request;
  await page.locator("#provider").selectOption("custom");
  await expect(page.locator("#model-picker")).toHaveValue(
    "gemini-3.5-flash-lite",
  );
  const response = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/models") &&
      r.request().postDataJSON().provider === "ollama",
  );
  release();
  await response;
  await expect(page.locator("#model-picker")).toHaveValue(
    "gemini-3.5-flash-lite",
  );
  await expect(page.locator("#model-picker option")).toHaveCount(2);
});

test("endpoint change reloads models and empty lists keep manual entry", async ({
  page,
}) => {
  await page.route("**/api/models", (route) =>
    route.fulfill({
      json: {
        models: route.request().postDataJSON().base_url.includes("empty")
          ? []
          : ["first-model"],
      },
    }),
  );
  await page.goto("/");
  await page.locator("#settings-open").click();
  await expect(page.locator("#model-picker")).toHaveValue("first-model");
  await page.locator("#base-url").fill("http://empty.example/v1");
  await page.locator("#base-url").press("Tab");
  await expect(page.locator("#model-status")).toContainText("候補はありません");
  await expect(page.locator("#model")).toHaveValue("first-model");
  await expect(page.locator("#manual-model-field")).toBeVisible();
});
