import { chromium } from "@playwright/test";
const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({
  viewport: { width: 1488, height: 1056 },
  deviceScaleFactor: 1,
});
const errors = [];
page.on("pageerror", (error) => errors.push(error.message));
await page.goto("http://127.0.0.1:7862");
await page.waitForLoadState("networkidle");
await page.screenshot({ path: "/tmp/zinro-desktop.png", fullPage: true });
console.log(
  JSON.stringify({
    errors,
    overflow: await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
  }),
);
await page.setViewportSize({ width: 390, height: 844 });
await page.screenshot({ path: "/tmp/zinro-mobile.png", fullPage: true });
await browser.close();
