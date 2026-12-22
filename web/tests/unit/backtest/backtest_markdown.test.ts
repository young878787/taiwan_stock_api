/** qlab 報告的 Markdown 安全子集：解析成區塊，一律以文字節點呈現。 */
import type { VNode } from "preact";
import { describe, expect, it } from "vitest";

import { parseInline, parseMarkdown } from "../../../src/backtest/report/markdown";
import { MarkdownView } from "../../../src/backtest/report/MarkdownView";

const REPORT = `# 投組回測報告

- 產出時間：2026-09-12
- **一律以含成本（淨）績效為準**
  - 子項 \`$close × $factor\`

## 績效總表

| 投組 | 年化 |
|---|---:|
| 因子 A | +6.7% |

\`\`\`
uv run python -m qlab backtest
| 不是表格 |
\`\`\`

> 引言
段落第一行
段落第二行
---
1. 一
2. 二
`;

describe("parseMarkdown", () => {
  it("標題、清單、表格、程式區塊、引言、段落、分隔線", () => {
    expect(parseMarkdown(REPORT)).toEqual([
      { type: "heading", level: 1, text: "投組回測報告" },
      {
        type: "list",
        ordered: false,
        items: [
          { depth: 0, text: "產出時間：2026-09-12" },
          { depth: 0, text: "**一律以含成本（淨）績效為準**" },
          { depth: 1, text: "子項 `$close × $factor`" },
        ],
      },
      { type: "heading", level: 2, text: "績效總表" },
      { type: "table", header: ["投組", "年化"], rows: [["因子 A", "+6.7%"]] },
      { type: "code", text: "uv run python -m qlab backtest\n| 不是表格 |" },
      { type: "quote", text: "引言" },
      { type: "paragraph", text: "段落第一行 段落第二行" },
      { type: "rule" },
      { type: "list", ordered: true, items: [{ depth: 0, text: "一" }, { depth: 0, text: "二" }] },
    ]);
  });

  it("沒有分隔列的直線開頭只是段落；沒收尾的程式區塊吃到底", () => {
    expect(parseMarkdown("| a | b |")).toEqual([{ type: "paragraph", text: "| a | b |" }]);
    expect(parseMarkdown("```\nx")).toEqual([{ type: "code", text: "x" }]);
    expect(parseMarkdown("")).toEqual([]);
  });

  it("行內只認粗體與行內程式碼；連結與 HTML 保持原文", () => {
    expect(parseInline("甲 **乙 `丙`** `**丁**` [戊](javascript:alert(1)) <b>")).toEqual([
      "甲 ",
      { type: "strong", children: ["乙 ", { type: "code", text: "丙" }] },
      " ",
      { type: "code", text: "**丁**" },
      " [戊](javascript:alert(1)) <b>",
    ]);
    expect(parseInline("a ** b ` c")).toEqual(["a ** b ` c"]);
  });
});

/** 走訪 VNode 樹：收集標籤、屬性名與文字。 */
function walk(node: unknown, out = { tags: new Set<string>(), props: new Set<string>(), text: [] as string[] }) {
  if (typeof node === "string" || typeof node === "number") out.text.push(String(node));
  else if (Array.isArray(node)) node.forEach((child) => walk(child, out));
  else if (node && typeof node === "object") {
    const vnode = node as VNode<Record<string, unknown>>;
    if (typeof vnode.type === "function") walk((vnode.type as (p: unknown) => unknown)(vnode.props), out);
    else {
      out.tags.add(vnode.type);
      Object.keys(vnode.props).forEach((key) => out.props.add(key));
      walk(vnode.props.children, out);
    }
  }
  return out;
}

it("MarkdownView 不用 innerHTML，惡意內容只是文字", () => {
  const evil = '<img src=x onerror="alert(1)">\n\n| <script>x</script> |\n|---|\n| [y](javascript:z) |';
  const { tags, props, text } = walk(MarkdownView({ markdown: evil }));
  expect([...props].filter((p) => /innerHTML|href|src|^on/i.test(p))).toEqual([]);
  expect(tags.has("img") || tags.has("script") || tags.has("a")).toBe(false);
  expect(text.join("")).toContain('<img src=x onerror="alert(1)">');
});
