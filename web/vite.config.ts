import preact from "@preact/preset-vite";
import { defineConfig } from "vitest/config";

/** 開發時的後端：`uv run python -m kstock.server --dev`。changeOrigin 必須為 false，否則寫入會被判為跨站（403）。 */
const API = { target: "http://127.0.0.1:8010", changeOrigin: false };

export default defineConfig({
  plugins: [preact()],
  // 小字型分片不內嵌成 data URL：內嵌會讓沒用到的分片也進首屏 CSS
  build: { assetsInlineLimit: 0 },
  server: { proxy: { "/api": API, "/serve": API } },
  test: { include: ["src/**/*.test.ts", "tests/unit/**/*.test.ts"] },
});
