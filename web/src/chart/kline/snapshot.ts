/** 截圖：函式庫只輸出圖面，這裡在上緣補一行標題（標的、週期、日期）。 */
import { FONT_FAMILY, type Palette } from "./theme";

const HEADER = 36;

export async function withTitle(picture: string, title: string, palette: Palette): Promise<string> {
  const image = new Image();
  image.src = picture;
  await image.decode();
  const ratio = window.devicePixelRatio || 1;
  const canvas = document.createElement("canvas");
  canvas.width = image.naturalWidth;
  canvas.height = image.naturalHeight + HEADER * ratio;
  const context = canvas.getContext("2d");
  if (!context) return picture;
  context.fillStyle = palette.background;
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.drawImage(image, 0, HEADER * ratio);
  context.scale(ratio, ratio);
  context.fillStyle = palette.text;
  context.font = `14px ${FONT_FAMILY}`;
  context.textBaseline = "middle";
  context.fillText(title, 12, HEADER / 2);
  return canvas.toDataURL("image/png");
}
