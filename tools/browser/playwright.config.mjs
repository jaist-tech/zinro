import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: ".",
  testMatch: "*.spec.mjs",
  timeout: 60000,
  fullyParallel: false,
  workers: 1,
  use: {
    baseURL: "http://127.0.0.1:7863",
    viewport: { width: 1488, height: 1056 },
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: {
    command: "../../.venv/bin/python fake_server.py",
    url: "http://127.0.0.1:7863",
    reuseExistingServer: false,
    timeout: 15000,
  },
  reporter: "list",
});
