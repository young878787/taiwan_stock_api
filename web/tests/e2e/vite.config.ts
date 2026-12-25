/** E2E 專用建置：打包示範頁與正式頁，輸出到 node_modules 內，與正式建置（首屏預算）分開。 */
import { fileURLToPath } from "node:url";
import preact from "@preact/preset-vite";
import { defineConfig } from "vite";

export const PORT = Number(process.env.KSTOCK_E2E_PORT ?? 4317);
/** 真實後端（同步與帳號測試用）；其餘測試的 API 都被 page.route 攔下，不會走到這裡。 */
export const API_PORT = PORT + 1;
/** backend.py 建立的測試帳號共用的密碼。 */
export const PASSWORD = "e2e-password";
/**
 * 只轉發標明要用真實後端的請求。關分頁時的補送（keepalive）會晚於 page.route 拆除，
 * 不擋的話，假 API 測試的線條會寫進真實後端，干擾同步測試。
 */
export const REAL_HEADER = "x-e2e-real";

export default defineConfig({
  root: fileURLToPath(new URL("../..", import.meta.url)),
  plugins: [preact()],
  build: {
    assetsInlineLimit: 0,
    outDir: "node_modules/.e2e-dist",
    rolldownOptions: {
      input: ["chart-demo.html", "backtest-demo.html", "index.html"].map((page) =>
        fileURLToPath(new URL(`../../${page}`, import.meta.url)),
      ),
    },
  },
  preview: { host: "127.0.0.1", port: PORT, strictPort: true, proxy: { "/api": { target: `http://127.0.0.1:${API_PORT}`, changeOrigin: false, bypass: (request) => (request.headers[REAL_HEADER] ? undefined : false) } } },
});
