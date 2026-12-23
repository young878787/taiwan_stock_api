/** 籌碼副圖、比較、除權息標記：三個圖層的進出口。掛載前先收著設定；分K 沒有日頻的籌碼與比較，切回來再恢復。 */
import type { ChartPort, ChipsPane, CompareSeries, CrosshairInfo } from "../../port";
import { isIntraday } from "../../model/intraday";
import type { ChartHost, PaneEntry } from "../host";
import { createChipsLayer } from "./chips_layer";
import { createCompareLayer } from "./compare_layer";
import { createEventLayer, type MarkListener } from "./event_layer";

export type ExtrasPort = Pick<ChartPort, "setChips" | "setCompare" | "setMarks" | "onMarkActivate">;

export interface ExtrasLayer {
  port: ExtrasPort;
  /** 掛載後呼叫；回傳卸載函式。 */
  attach(): () => void;
  /** K 棒整批改變（換標的、週期、復權、進出重播）或主題改變：全部重算。 */
  sync(): void;
  /** 重播往前走，K 棒只在尾端增加。 */
  advance(): void;
  /** 指標清單改變：成交量的座標軸可能剛建立。 */
  indicatorsChanged(): void;
  /** 目前的籌碼副圖，由上到下。 */
  panes(): PaneEntry[];
  /** 第 index 根的值，併進 CrosshairInfo。 */
  valuesAt(index: number): Pick<CrosshairInfo, "chips" | "compare">;
}

export const createExtras = (host: ChartHost): ExtrasLayer => {
  let chips: readonly ChipsPane[] = [];
  let compare: readonly CompareSeries[] = [];
  let exDividend = false;
  const listeners = new Set<MarkListener>();
  let layers: {
    chips: ReturnType<typeof createChipsLayer>;
    compare: ReturnType<typeof createCompareLayer>;
    events: ReturnType<typeof createEventLayer>;
  } | null = null;

  let daily = true;
  const applyDaily = () => {
    daily = !isIntraday(host.interval());
    layers?.chips.set(daily ? chips : []);
    layers?.compare.set(daily ? compare : []);
  };

  return {
    port: {
      setChips(next) {
        chips = next;
        if (daily) layers?.chips.set(next);
      },
      setCompare(next) {
        compare = next;
        if (daily) layers?.compare.set(next);
        host.emitValues();
      },
      setMarks(options) {
        if (options.exDividend === exDividend) return;
        exDividend = options.exDividend;
        layers?.events.set(exDividend);
      },
      onMarkActivate(listener) {
        listeners.add(listener);
        return () => listeners.delete(listener);
      },
    },
    attach() {
      const { chart } = host.view() ?? {};
      if (!chart) return () => {};
      // 圖例的漲跌幅跟著基準日重取；每個影格最多一次
      let frame = 0;
      const onBase = () => {
        frame ||= requestAnimationFrame(() => {
          frame = 0;
          host.emitValues();
        });
      };
      const created = {
        chips: createChipsLayer(chart, host),
        compare: createCompareLayer(chart, host, onBase),
        events: createEventLayer(chart, host, (events, at) => listeners.forEach((l) => l(events, at))),
      };
      layers = created;
      applyDaily();
      created.events.set(exDividend);
      return () => {
        cancelAnimationFrame(frame);
        created.events.dispose();
        layers = null;
      };
    },
    sync() {
      if (daily === isIntraday(host.interval())) applyDaily();
      else {
        layers?.chips.sync();
        layers?.compare.sync();
      }
      layers?.events.update();
    },
    advance() {
      layers?.chips.advance();
      layers?.compare.advance();
      layers?.events.update();
    },
    indicatorsChanged: () => layers?.events.liftVolume(),
    panes: () => layers?.chips.entries() ?? [],
    valuesAt(index) {
      if (!layers) return {};
      const [shown, compared] = [layers.chips.valuesAt(index), layers.compare.valuesAt(index)];
      return { ...(shown.length > 0 && { chips: shown }), ...(compared.length > 0 && { compare: compared }) };
    },
  };
};
