import js from "@eslint/js";
import tseslint from "typescript-eslint";

/** 只有 src/data 能直接連網與存取 IndexedDB；其他前端程式一律經資料層。 */
const DATA_ONLY = "資料只能經 web/src/data 取得（src/data 的公開介面）";
const DATA_GLOBALS = ["fetch", "XMLHttpRequest", "indexedDB"];
const IDB_IMPORT = { group: ["idb-keyval", "idb-keyval/*"], message: DATA_ONLY };
/** 繪圖函式庫只能在轉接層使用，日後才換得掉（設計文件 D5）。 */
const CHART_IMPORT = { group: ["klinecharts", "klinecharts/*"], message: "klinecharts 只能在 web/src/chart/kline 使用；其他地方用 ChartPort" };

/** 日誌、告警與上游內容一律以文字節點呈現，任何地方都不得把字串當 HTML 插入。 */
const TEXT_ONLY = "不得把字串當 HTML 插入；一律用 JSX 文字節點";
const HTML_SINKS = [
  "JSXAttribute[name.name='dangerouslySetInnerHTML']",
  "Property[key.name='dangerouslySetInnerHTML']",
  "MemberExpression[property.name=/^(innerHTML|outerHTML|insertAdjacentHTML)$/]",
].map((selector) => ({ selector, message: TEXT_ONLY }));

export default tseslint.config(
  { ignores: ["dist/", "node_modules/", "playwright-report/", "test-results/"] },
  js.configs.recommended,
  ...tseslint.configs.strict,
  { rules: { "no-console": "error" } },
  { files: ["src/**/*.{ts,tsx}"], rules: { "no-restricted-syntax": ["error", ...HTML_SINKS] } },
  // 沒人接的 Promise 會讓錯誤無聲消失（硬邊界 HB-22）；刻意不等時寫 `void f()`，且 f 自己要處理錯誤
  {
    files: ["src/**/*.{ts,tsx}"],
    languageOptions: { parserOptions: { projectService: true, tsconfigRootDir: import.meta.dirname } },
    rules: { "@typescript-eslint/no-floating-promises": "error", "@typescript-eslint/no-misused-promises": "error" },
  },
  { files: ["scripts/**/*.mjs"], languageOptions: { globals: { process: "readonly", URL: "readonly" } } },
  {
    files: ["src/**/*.{ts,tsx}"],
    ignores: ["src/data/**"],
    rules: {
      "no-restricted-globals": ["error", ...DATA_GLOBALS.map((name) => ({ name, message: DATA_ONLY }))],
      "no-restricted-properties": [
        "error",
        ...["window", "globalThis", "self"].flatMap((object) =>
          DATA_GLOBALS.map((property) => ({ object, property, message: DATA_ONLY })),
        ),
      ],
      "no-restricted-imports": ["error", { patterns: [IDB_IMPORT, CHART_IMPORT] }],
    },
  },
  // 同名規則後者整個取代前者，所以兩個例外資料夾各自列出仍受限的匯入
  { files: ["src/data/**/*.{ts,tsx}"], rules: { "no-restricted-imports": ["error", { patterns: [CHART_IMPORT] }] } },
  { files: ["src/chart/kline/**/*.ts"], rules: { "no-restricted-imports": ["error", { patterns: [IDB_IMPORT] }] } },
);
