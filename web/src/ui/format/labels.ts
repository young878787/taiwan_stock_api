/** 畫面文字。錯誤分類保留代碼（除錯 SOP 依代碼查處置）。 */
import type { DrawingTool } from "../../chart";
import type { SystemStatus } from "../../data";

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

export const MARKETS = { TSE: "上市", OTC: "上櫃", EMG: "興櫃" } as const;

export const INTERVALS = [
  ["1d", "日"],
  ["1w", "週"],
  ["1mo", "月"],
] as const;

export const ADJUSTS = [
  ["none", "原始價"],
  ["forward", "前復權"],
] as const;

/** [工具, 名稱, 工具列短名] */
export const TOOLS: readonly (readonly [DrawingTool, string, string])[] = [
  ["trend_line", "趨勢線", "趨勢"],
  ["horizontal_line", "水平線", "水平"],
  ["ray", "射線", "射線"],
  ["parallel_channel", "平行通道", "通道"],
  ["fib_retracement", "費波那契回撤", "費波"],
  ["rectangle", "矩形", "矩形"],
  ["text", "文字", "文字"],
  ["long_position", "多單規劃", "多單"],
  ["short_position", "空單規劃", "空單"],
];

export const toolName = (tool: DrawingTool): string => TOOLS.find(([id]) => id === tool)?.[1] ?? tool;

/** 後端時間一律是台北時區的 ISO 字串：直接取到秒。 */
export const timeText = (iso: string | null | undefined): string => (iso ? iso.slice(0, 19).replace("T", " ") : "—");
