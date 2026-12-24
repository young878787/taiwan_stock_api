/** 畫面文字。錯誤分類保留代碼（除錯 SOP 依代碼查處置）。 */
import type { ChipsKind, DrawingTool } from "../../chart";
import type { SystemStatus } from "../../data";
import { catalog } from "../../indicators/catalog";

export type Light = SystemStatus["overall"];

export const LIGHTS: Record<Light, string> = { green: "正常", yellow: "注意", red: "異常" };

export const JOB_STATES: Record<string, string> = {
  scheduled: "已排程",
  running: "執行中",
  success: "成功",
  skipped_holiday: "休市略過",
  retry_wait: "等待重試",
  failed: "失敗",
  quarantined: "已隔離",
};

export const TRIGGERS: Record<string, string> = { schedule: "排程", catch_up: "補跑", chained: "連鎖", manual: "手動" };

const TABLES: Record<string, string> = { daily: "日K", institutional: "三大法人", margin: "融資融券" };
export const tableName = (table: string): string => TABLES[table] ?? table;

type Reason = SystemStatus["reasons"][number];
/** 燈號原因的白話；沒有對應的照後端的說明顯示。 */
export function reasonText({ rule, detail }: Pick<Reason, "rule" | "detail">): string {
  if (rule === "heartbeat_stale") return "資料採集沒有在執行：已有的資料照常可看，但不會自動更新";
  // 後端的說明以資料表代號開頭，例如「daily 資料至 2026-12-18…」
  if (rule === "freshness_lag") return detail.replace(/^\w+/, tableName);
  return detail;
}
/** 看到這個原因時可以做什麼。 */
export const REASON_HINTS: Record<string, string> = {
  heartbeat_stale: "正在回補歷史資料時採集會先停下，屬正常，完成後再啟動；其他情況請啟動 kstock-collector 服務（維運手冊）。",
};

export const MARKETS = { TSE: "上市", OTC: "上櫃", EMG: "興櫃" } as const;

export const INTERVALS = [
  ["15m", "15分"],
  ["1h", "1時"],
  ["4h", "4時"],
  ["1d", "日"],
  ["1w", "週"],
  ["1mo", "月"],
] as const;

export const ADJUSTS = [
  ["none", "原始價"],
  ["forward", "前復權"],
] as const;

export const CHIPS_NAMES: Record<ChipsKind, string> = { institutional: "三大法人", margin: "融資融券" };

const TOOL_NAMES: Record<DrawingTool, string> = {
  trend_line: "趨勢線",
  ray: "射線",
  horizontal_line: "水平線",
  horizontal_ray: "水平射線",
  vertical_line: "垂直線",
  cross_line: "十字線",
  arrow: "箭頭",
  parallel_channel: "平行通道",
  rectangle: "矩形",
  ellipse: "橢圓",
  triangle: "三角形",
  polyline: "折線",
  brush: "畫筆",
  highlighter: "螢光筆",
  fib_retracement: "費波回撤",
  fib_extension: "費波擴展",
  fib_channel: "費波通道",
  long_position: "多單規劃",
  short_position: "空單規劃",
  text: "文字",
  callout: "標註框",
  price_label: "價格標籤",
  measure: "量尺",
  limit_price: "漲跌停價線",
};
export const toolName = (tool: DrawingTool): string => TOOL_NAMES[tool] ?? tool;

export interface ToolGroup {
  name: string;
  sections: readonly { name: string; tools: readonly DrawingTool[] }[];
}
/** 工具列的分組，依序由上而下；第一個工具是這一組的預設。 */
export const TOOL_GROUPS: readonly ToolGroup[] = [
  {
    name: "線條",
    sections: [
      { name: "趨勢", tools: ["trend_line", "ray", "arrow"] },
      { name: "水平與垂直", tools: ["horizontal_line", "horizontal_ray", "vertical_line", "cross_line"] },
    ],
  },
  {
    name: "通道與費波",
    sections: [
      { name: "通道", tools: ["parallel_channel"] },
      { name: "費波", tools: ["fib_retracement", "fib_extension", "fib_channel"] },
    ],
  },
  { name: "圖形", sections: [{ name: "圖形", tools: ["rectangle", "ellipse", "triangle", "polyline"] }] },
  { name: "手繪", sections: [{ name: "手繪", tools: ["brush", "highlighter"] }] },
  {
    name: "部位與量測",
    sections: [
      { name: "部位", tools: ["long_position", "short_position"] },
      { name: "量測", tools: ["measure", "limit_price"] },
    ],
  },
  { name: "文字與標註", sections: [{ name: "文字與標註", tools: ["text", "callout", "price_label"] }] },
];

/** 圖例與清單用的短名：名稱＋數值參數，例如「MACD 12, 26, 9」。 */
export const indicatorName = ({ id, params }: { id: string; params: Record<string, unknown> }): string =>
  `${catalog.indicators.find((s) => s.id === id)?.short_name ?? id} ${Object.values(params).filter((v) => typeof v === "number").join(", ")}`.trim();

/** 後端時間一律是台北時區的 ISO 字串：直接取到秒。 */
export const timeText = (iso: string | null | undefined): string => (iso ? iso.slice(0, 19).replace("T", " ") : "—");
