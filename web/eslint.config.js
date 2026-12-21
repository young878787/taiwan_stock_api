import js from "@eslint/js";
import tseslint from "typescript-eslint";

/** 只有 src/data 能直接連網與存取 IndexedDB；其他前端程式一律經資料層。 */
const DATA_ONLY = "資料只能經 web/src/data 取得（src/data 的公開介面）";
const DATA_GLOBALS = ["fetch", "XMLHttpRequest", "indexedDB"];

export default tseslint.config(
  { ignores: ["dist/", "node_modules/", "playwright-report/", "test-results/"] },
  js.configs.recommended,
  ...tseslint.configs.strict,
  { rules: { "no-console": "error" } },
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
      "no-restricted-imports": ["error", { patterns: [{ group: ["idb-keyval", "idb-keyval/*"], message: DATA_ONLY }] }],
    },
  },
);
