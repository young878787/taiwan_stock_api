/**
 * 首屏預算（設計文件 §7）：index.html 直接引用的 JS＋CSS（含 modulepreload 與行內）gzip 後 ≤ 200 KB。
 * 延遲載入的 chunk 不計。
 * 另列字型分片的上限供參考：把主程式裡所有字串（含錯誤訊息）都當成會顯示。
 * 字型預算（首屏實際下載 ≤ 800 KB）由 tests/e2e/shell/shell_layout.e2e.ts 以瀏覽器實測把關。
 * 用法：node scripts/check-size.mjs [dist 資料夾]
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

/** text 會用到的 woff2 分片。Inter 排在 Huninn 前面：兩者都有的字只下載 Inter。 */
function fontFiles(css, text) {
  const faces = [...css.matchAll(/@font-face\s*\{([^}]*)\}/g)].flatMap(([, face]) => {
    const url = /url\(["']?([^"')]+\.woff2)["']?\)/.exec(face)?.[1];
    const ranges = [...(/unicode-range:([^;]*)/i.exec(face)?.[1] ?? "U+0-10FFFF").matchAll(/U\+([0-9a-f?]+)(?:-([0-9a-f]+))?/gi)].map(
      ([, from, to]) => [parseInt(from.replaceAll("?", "0"), 16), parseInt(to ?? from.replaceAll("?", "f"), 16)],
    );
    return url ? [{ url, ranges, inter: face.includes("Inter") }] : [];
  });
  faces.sort((a, b) => Number(b.inter) - Number(a.inter));
  const files = new Set();
  for (const char of new Set(text)) {
    const point = char.codePointAt(0);
    const face = faces.find(({ ranges }) => ranges.some(([from, to]) => point >= from && point <= to));
    if (face) files.add(face.url);
  }
  return [...files];
}

const first = assets(readFileSync(join(dist, "index.html"), "utf-8"));
const source = first.map(({ content }) => content.toString()).filter((content) => !content.includes("@font-face")).join("");
const fonts = first.filter(({ name }) => name.endsWith(".css")).flatMap(({ content }) => fontFiles(content.toString(), source));
const fontTotal = fonts.reduce((sum, url) => sum + readAsset(url).length, 0);
process.stdout.write(`字型分片上限 ${fonts.length} 片、${report(fontTotal)}（全部字串都顯示時；實際首屏下載量由 E2E 把關）\n`);
