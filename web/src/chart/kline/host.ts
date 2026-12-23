/** 圖表各圖層（導覽、副圖、籌碼、比較、標記）共用的現況讀取口。只有 adapter 建立它。 */
import type { Chart } from "klinecharts";

import type { AdjustEvent, BarColumns } from "../../data";
import type { Timeline } from "../model/timeline";
import type { AdjustView, ChartBar, ChartError, ChartInterval, PaneKey, PriceScale, SeriesMeta, ThemeName } from "../port";

export const CANDLE = "candle_pane";

export interface PaneEntry {
  key: Exclude<PaneKey, { kind: "main" }>;
  /** 函式庫的副圖代號。 */
  paneId: string;
}

export interface ChartHost {
  /** 尚未掛載時為 null。 */
  view(): { chart: Chart; container: HTMLElement } | null;
  /** 畫面上的 K 棒；重播中只到重播日。 */
  bars(): readonly ChartBar[];
  timeline(): Timeline;
  interval(): ChartInterval;
  adjust(): AdjustView;
  scale(): PriceScale;
  theme(): ThemeName;
  meta(): SeriesMeta | null;
  /** 完整日 K 原始價。重播中含重播日之後的資料，使用前必須以 replayDate() 截斷。 */
  columns(): BarColumns | null;
  /** 重播日；null＝不在重播。任何新資料都要截到這一天（含）。 */
  replayDate(): string | null;
  /** 已依重播日截斷的除權息事件。 */
  events(): readonly AdjustEvent[];
  /** 由上到下的副圖（指標、籌碼）。 */
  panes(): PaneEntry[];
  /** 圖例的值或位置變了。 */
  emitLayout(): void;
  /** 十字線不是由滑鼠移動、而是由程式改變時通知（函式庫此時不發事件）；null＝不在圖上。 */
  emitCrosshair(index: number | null): void;
  /** 只有圖例的值變了：十字線在圖上時重送那一根，否則是最後一根。 */
  emitValues(): void;
  onError(error: ChartError): void;
}
