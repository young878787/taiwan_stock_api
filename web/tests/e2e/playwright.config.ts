/**
 * E2E（離線：API 以 page.route 攔截，見 chart_mock.ts、shell/shell_mock.ts）。`pnpm -C web test:e2e`。
 * 例外：線條同步要驗證真實的版本比對與 SSE，另起一個只綁本機、資料夾全新的後端。
 * 效能量測（perf 專案）排在功能測試之後單獨跑，避免互相搶 CPU。
 */
import { defineConfig } from "@playwright/test";

import { API_PORT, PORT } from "./vite.config";

/** 多個 worktree 同時跑時以 KSTOCK_E2E_PORT 錯開（後端用下一個埠），KSTOCK_E2E_WORKERS 限制並行數。 */
const URL = `http://127.0.0.1:${PORT}`;

export default defineConfig({
  testDir: ".",
  testMatch: "*.e2e.ts",
  outputDir: "../../test-results",
  fullyParallel: true,
  workers: Number(process.env.KSTOCK_E2E_WORKERS ?? 4),
  forbidOnly: true,
  reporter: [["list"]],
  timeout: 30_000,
  use: { baseURL: URL, viewport: { width: 1280, height: 720 } },
  projects: [
    { name: "functional", testIgnore: "**/*_perf.e2e.ts" },
    { name: "perf", testMatch: "chart_perf.e2e.ts", dependencies: ["functional"], fullyParallel: false },
    // 量測彼此也不能搶 CPU，再排在圖表量測之後
    { name: "shell-perf", testMatch: "**/shell_perf.e2e.ts", dependencies: ["perf"] },
  ],
  webServer: [
    {
      command: "pnpm exec vite build -c tests/e2e/vite.config.ts && pnpm exec vite preview -c tests/e2e/vite.config.ts",
      cwd: "../..",
      url: `${URL}/chart-demo.html`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
    {
      command: `rm -rf web/node_modules/.e2e-data && uv run python -m kstock.server --port ${API_PORT}`,
      cwd: "../../..",
      env: { KSTOCK_DATA_DIR: "web/node_modules/.e2e-data" },
      url: `http://127.0.0.1:${API_PORT}/api/v2/user/watchlists`,
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
