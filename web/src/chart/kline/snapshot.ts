/** 截圖：圖面之上補一行標題（標的、週期、日期）。 */
import type { Chart } from "klinecharts";

import { CANDLE } from "./host";
import { FONT_FAMILY, type Palette } from "./theme";
import { PANE_HEIGHT } from "./viewport/panes";

const HEADER = 36;

/**
 * 目前的圖面。函式庫的匯出遇到高度 0 的副圖（有一塊最大化時）會失敗，收合的副圖也會畫出壓扁的線：
 * 這兩種情形改由畫面上的畫布自己拼。
 */
export function chartPicture(chart: Chart, container: HTMLElement, paneIds: readonly string[], palette: Palette): string {
  const heights = [CANDLE, ...paneIds].map((id) => ({ id, top: chart.getSize(id)?.top ?? 0, height: chart.getSize(id)?.height ?? 0 }));
  const folded = heights.filter(({ height }) => height <= PANE_HEIGHT.collapsed);
  const canvas = document.createElement("canvas");
  const context = canvas.getContext("2d");
  if (folded.length === 0 || !context) return chart.getConvertPictureUrl(true, "png", palette.background);
  const ratio = window.devicePixelRatio || 1;
  const frame = container.getBoundingClientRect();
  canvas.width = frame.width * ratio;
  canvas.height = frame.height * ratio;
  context.scale(ratio, ratio);
  context.fillStyle = palette.background;
  context.fillRect(0, 0, frame.width, frame.height);
  const skipped = folded.map(({ id }) => chart.getDom(id));
  for (const source of container.querySelectorAll("canvas")) {
    const { left, top, width, height } = source.getBoundingClientRect();
    if (width === 0 || height === 0 || source.width === 0 || source.height === 0 || skipped.some((pane) => pane?.contains(source))) continue;
    context.drawImage(source, left - frame.left, top - frame.top, width, height);
  }
  context.fillStyle = palette.grid;
  for (const { top, height } of heights) if (top > 0 && height > 0) context.fillRect(0, top - 1, frame.width, 1);
  return canvas.toDataURL("image/png");
}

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
