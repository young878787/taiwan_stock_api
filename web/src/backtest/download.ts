/** 把文字存成檔案；欄位依 RFC 4180 跳脫。 */

/** Excel 靠 BOM 認出 UTF-8。 */
const BOM = "\uFEFF";

export type Cell = string | number | boolean | null | undefined;

function cell(value: Cell): string {
  if (value === null || value === undefined) return "";
  const text = String(value);
  return /[",\r\n]/.test(text) ? `"${text.replaceAll('"', '""')}"` : text;
}

export const toCsv = (rows: readonly (readonly Cell[])[]): string => `${BOM}${rows.map((row) => `${row.map(cell).join(",")}\r\n`).join("")}`;

export function saveCsv(name: string, text: string): void {
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = name;
  link.click();
  URL.revokeObjectURL(url);
}
