/**
 * qlab 報告的 Markdown 安全子集：標題、段落、清單、表格、程式區塊、引言、分隔線，
 * 行內只認 `程式碼` 與 **粗體**。解析結果只有文字，不產生 HTML；連結與標籤保持原文。
 */

export type Inline = string | { type: "code"; text: string } | { type: "strong"; children: Inline[] };

export type Block =
  | { type: "heading"; level: number; text: string }
  | { type: "paragraph" | "quote" | "code"; text: string }
  | { type: "list"; ordered: boolean; items: { depth: number; text: string }[] }
  | { type: "table"; header: string[]; rows: string[][] }
  | { type: "rule" };

const HEADING = /^(#{1,6})\s+(.*)$/;
const ITEM = /^(\s*)(?:([-*+])|\d+[.)])\s+(.*)$/;
const RULE = /^\s*(-{3,}|\*{3,}|_{3,})\s*$/;
const FENCE = /^\s*```/;

const cells = (line: string): string[] =>
  line
    .trim()
    .replace(/^\|/, "")
    .replace(/(?<!\\)\|$/, "")
    .split(/(?<!\\)\|/)
    .map((cell) => cell.trim().replaceAll("\\|", "|"));

/** 表格＝直線開頭的表頭，下一行是每格都只有 `-`／`:` 的分隔列。 */
const startsTable = (line: string, next: string | undefined): boolean =>
  line.trim().startsWith("|") && !!next?.includes("|") && cells(next).every((cell) => /^:?-+:?$/.test(cell));

/** 段落在遇到任何其他區塊的開頭時結束。 */
const startsBlock = (line: string, next: string | undefined): boolean =>
  line.trim() === "" ||
  HEADING.test(line) ||
  RULE.test(line) ||
  ITEM.test(line) ||
  FENCE.test(line) ||
  line.startsWith(">") ||
  startsTable(line, next);

export function parseMarkdown(source: string): Block[] {
  const lines = source.replaceAll("\r\n", "\n").split("\n");
  const blocks: Block[] = [];
  let i = 0;
  const at = (index: number) => lines[index] as string;
  while (i < lines.length) {
    const line = at(i);
    const heading = HEADING.exec(line);
    if (line.trim() === "") {
      i++;
    } else if (FENCE.test(line)) {
      const body: string[] = [];
      for (i++; i < lines.length && !FENCE.test(at(i)); i++) body.push(at(i));
      blocks.push({ type: "code", text: body.join("\n") });
      i++;
    } else if (heading) {
      blocks.push({ type: "heading", level: (heading[1] as string).length, text: (heading[2] as string).trim() });
      i++;
    } else if (RULE.test(line)) {
      blocks.push({ type: "rule" });
      i++;
    } else if (startsTable(line, lines[i + 1])) {
      const header = cells(line);
      const rows: string[][] = [];
      for (i += 2; i < lines.length && at(i).trim().startsWith("|"); i++) rows.push(cells(at(i)));
      blocks.push({ type: "table", header, rows });
    } else if (ITEM.test(line)) {
      const ordered = ITEM.exec(line)?.[2] === undefined;
      const items: { depth: number; text: string }[] = [];
      for (; i < lines.length; i++) {
        const item = ITEM.exec(at(i));
        if (!item || RULE.test(at(i))) break;
        items.push({ depth: Math.min(3, Math.floor((item[1] as string).length / 2)), text: (item[3] as string).trim() });
      }
      blocks.push({ type: "list", ordered, items });
    } else if (line.startsWith(">")) {
      const body: string[] = [];
      for (; i < lines.length && at(i).startsWith(">"); i++) body.push(at(i).replace(/^>\s?/, ""));
      blocks.push({ type: "quote", text: body.join(" ") });
    } else {
      const body = [line.trim()];
      for (i++; i < lines.length && !startsBlock(at(i), lines[i + 1]); i++) body.push(at(i).trim());
      blocks.push({ type: "paragraph", text: body.join(" ") });
    }
  }
  return blocks;
}

const INLINE = /`([^`]+)`|\*\*(?=\S)((?:`[^`]*`|[^`])+?)\*\*/g;

export function parseInline(text: string): Inline[] {
  const out: Inline[] = [];
  let from = 0;
  for (const match of text.matchAll(INLINE)) {
    if (match.index > from) out.push(text.slice(from, match.index));
    out.push(
      match[1] !== undefined
        ? { type: "code", text: match[1] }
        : { type: "strong", children: parseInline(match[2] as string) },
    );
    from = match.index + match[0].length;
  }
  if (from < text.length) out.push(text.slice(from));
  return out;
}
