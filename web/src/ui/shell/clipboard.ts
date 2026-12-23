/** 剪貼簿。只有 HTTPS 或 localhost 能用；區網網址以 http 開啟時 navigator.clipboard 不存在。 */

/** 不能複製圖片的原因；可以複製時為 null。 */
export function copyImageProblem(): string | null {
  if (!window.isSecureContext) return "需以 HTTPS 或 localhost 開啟";
  return typeof ClipboardItem === "undefined" || !navigator.clipboard ? "這個瀏覽器不支援" : null;
}

/** data URL → Blob。不用 fetch：連網只能在 data 層。 */
export function dataUrlToBlob(url: string): Blob {
  const [head = "", body = ""] = url.split(",");
  return new Blob([Uint8Array.from(atob(body), (char) => char.charCodeAt(0))], { type: /^data:([^;]+)/.exec(head)?.[1] ?? "" });
}

/** 直接交出 Promise：等圖片產生完才呼叫的話，瀏覽器會認為已經不是使用者的動作。 */
export const copyImage = async (picture: Promise<string>): Promise<void> =>
  navigator.clipboard.write([new ClipboardItem({ "image/png": picture.then(dataUrlToBlob) })]);

export const copyText = async (text: string): Promise<void> => navigator.clipboard.writeText(text);
