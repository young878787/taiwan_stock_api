/**
 * 首屏預算（設計文件 §7）：index.html 直接引用的 JS＋CSS（含 modulepreload 與行內）gzip 後 ≤ 200 KB。
 * 延遲載入的 chunk 不計。用法：node scripts/check-size.mjs [dist 資料夾]
 */
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const LIMIT_BYTES = 200_000;
const dist = resolve(process.argv[2] ?? fileURLToPath(new URL("../dist", import.meta.url)));

const attribute = (tag, name) => new RegExp(`\\s${name}="([^"]*)"`).exec(tag)?.[1];

function assets(html) {
  const found = [];
  for (const [, tag, body] of html.matchAll(/<script\b([^>]*)>([\s\S]*?)<\/script>/g)) {
    const src = attribute(tag, "src");
    if (src) found.push({ name: src, content: readAsset(src) });
    else if (body.trim()) found.push({ name: "（行內 script）", content: body });
  }
  for (const [, tag] of html.matchAll(/<link\b([^>]*)>/g)) {
    if (["stylesheet", "modulepreload"].includes(attribute(tag, "rel"))) {
      const href = attribute(tag, "href");
      found.push({ name: href, content: readAsset(href) });
    }
  }
  for (const [, body] of html.matchAll(/<style\b[^>]*>([\s\S]*?)<\/style>/g)) found.push({ name: "（行內 style）", content: body });
  return found;
}

function readAsset(url) {
  if (/^(?:[a-z]+:)?\/\//i.test(url)) throw new Error(`首屏不得引用外部資源：${url}`);
  return readFileSync(join(dist, url));
}

const report = (bytes) => `${(bytes / 1000).toFixed(2)} KB`;
let total = 0;
for (const { name, content } of assets(readFileSync(join(dist, "index.html"), "utf-8"))) {
  const size = gzipSync(content).length;
  total += size;
  process.stdout.write(`  ${name}  gzip ${report(size)}\n`);
}
process.stdout.write(`首屏 JS+CSS gzip 合計 ${report(total)}（上限 ${report(LIMIT_BYTES)}）\n`);
if (total > LIMIT_BYTES) {
  process.stderr.write(`超出首屏預算 ${report(total - LIMIT_BYTES)}\n`);
  process.exit(1);
}
