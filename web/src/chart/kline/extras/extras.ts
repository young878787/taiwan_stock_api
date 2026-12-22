/** 籌碼副圖、比較、除權息標記（第二期 W3）。 */
import type { ChartPort, CrosshairInfo } from "../../port";
import type { ChartHost, PaneEntry } from "../host";

export type ExtrasPort = Pick<ChartPort, "setChips" | "setCompare" | "setMarks" | "onMarkActivate">;

export interface ExtrasLayer {
  port: ExtrasPort;
  /** 掛載後呼叫；回傳卸載函式。 */
  attach(): () => void;
  /** K 棒整批改變（換標的、週期、復權、進出重播）或主題改變：全部重算。 */
  sync(): void;
  /** 重播往前走，K 棒只在尾端增加。 */
  advance(): void;
  /** 目前的籌碼副圖，由上到下。 */
  panes(): PaneEntry[];
  /** 第 index 根的值，併進 CrosshairInfo。 */
  valuesAt(index: number): Pick<CrosshairInfo, "chips" | "compare">;
}

export const createExtras: (host: ChartHost) => ExtrasLayer = () => {
  return {
    port: { setChips: () => {}, setCompare: () => {}, setMarks: () => {}, onMarkActivate: () => () => {} },
    attach: () => () => {},
    sync: () => {},
    advance: () => {},
    panes: () => [],
    valuesAt: () => ({}),
  };
};
