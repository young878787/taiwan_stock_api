/**
 * 替 dist 裡的文字檔產生預壓縮的 `.br`：API 只送現成的壓縮檔，不即時壓縮（src/kstock/server/static/files.py）。
 * 用法：node scripts/precompress.mjs [dist 資料夾]
 */
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { extname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { brotliCompressSync } from "node:zlib";

const TEXT = new Set([".js", ".css", ".html", ".svg", ".json"]);
const dist = resolve(process.argv[2] ?? fileURLToPath(new URL("../dist", import.meta.url)));

let count = 0;
for (const entry of readdirSync(dist, { recursive: true, withFileTypes: true })) {
  if (!entry.isFile() || !TEXT.has(extname(entry.name))) continue;
  const path = join(entry.parentPath, entry.name);
  writeFileSync(`${path}.br`, brotliCompressSync(readFileSync(path)));
  count += 1;
}
process.stdout.write(`預壓縮 ${count} 個檔案\n`);
