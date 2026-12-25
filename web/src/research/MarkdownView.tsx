/** Markdown 安全子集 → Preact 節點。內容一律是文字節點（不用 innerHTML，不產生連結或圖片）。 */
import type { JSX } from "preact";

import { parseInline, parseMarkdown, type Block, type Inline } from "./markdown";

function inline(parts: readonly Inline[]): (string | JSX.Element)[] {
  return parts.map((part, i) => {
    if (typeof part === "string") return part;
    if (part.type === "code") return <code key={i}>{part.text}</code>;
    return <strong key={i}>{inline(part.children)}</strong>;
  });
}

const text = (value: string) => inline(parseInline(value));

function block(item: Block, key: number): JSX.Element {
  switch (item.type) {
    case "heading": {
      // 頁面本身已用掉前兩層標題
      const Tag = `h${Math.min(6, item.level + 2)}` as "h3";
      return <Tag key={key}>{text(item.text)}</Tag>;
    }
    case "paragraph":
      return <p key={key}>{text(item.text)}</p>;
    case "quote":
      return <blockquote key={key}>{text(item.text)}</blockquote>;
    case "code":
      return (
        <pre key={key}>
          <code>{item.text}</code>
        </pre>
      );
    case "rule":
      return <hr key={key} />;
    case "list": {
      const Tag = item.ordered ? "ol" : "ul";
      return (
        <Tag key={key}>
          {item.items.map((entry, i) => (
            <li key={i} class={entry.depth > 0 ? `rs-md-depth-${entry.depth}` : undefined}>
              {text(entry.text)}
            </li>
          ))}
        </Tag>
      );
    }
    case "table":
      return (
        <div key={key} class="bt-scroll">
          <table>
            <thead>
              <tr>
                {item.header.map((cell, i) => (
                  <th key={i}>{text(cell)}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {item.rows.map((row, r) => (
                <tr key={r}>
                  {row.map((cell, i) => (
                    <td key={i}>{text(cell)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
  }
}

export function MarkdownView({ markdown }: { markdown: string }) {
  return <div class="rs-md">{parseMarkdown(markdown).map(block)}</div>;
}
