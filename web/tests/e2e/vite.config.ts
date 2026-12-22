/** E2E 專用建置：打包示範頁與正式頁，輸出到 node_modules 內，與正式建置（首屏預算）分開。 */
import { fileURLToPath } from "node:url";
import preact from "@preact/preset-vite";
import { defineConfig } from "vite";

export const PORT = 4317;

export default defineConfig({
  root: fileURLToPath(new URL("../..", import.meta.url)),
  plugins: [preact()],
  build: {
    outDir: "node_modules/.e2e-dist",
    rolldownOptions: {
      input: ["chart-demo.html", "backtest-demo.html", "index.html"].map((page) =>
        fileURLToPath(new URL(`../../${page}`, import.meta.url)),
      ),
    },
  },
  preview: { host: "127.0.0.1", port: PORT, strictPort: true },
});
