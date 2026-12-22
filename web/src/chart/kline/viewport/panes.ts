/** 副圖的高度、收合、最大化與順序。存檔在版面裡，這裡只負責套到圖上與回報使用者拖出來的高度。 */
import type { PaneOptions } from "klinecharts";

import type { PaneKey, PaneSize } from "../../port";
import { CANDLE, type ChartHost, type PaneEntry } from "../host";

export const PANE_HEIGHT = { min: 60, max: 600, normal: 100, collapsed: 28 } as const;
/** 拖分隔線時主圖至少留這麼高。 */
const MAIN_MIN = 100;
/** 副圖合計最多佔圖表區的比例；超過時等比縮小顯示。 */
const SUB_SHARE = 0.6;

export const keyText = (key: PaneKey): string =>
  key.kind === "indicator" ? `indicator:${key.index}` : key.kind === "chips" ? `chips:${key.chips}` : "main";

const clampHeight = (height: number): number => Math.min(PANE_HEIGHT.max, Math.max(PANE_HEIGHT.min, Math.round(height)));

/** 展開中的副圖要縮成幾倍，合計（含收合的）才不超過圖表區的六成。 */
export function paneScale(open: readonly number[], collapsed: number, available: number): number {
  const total = open.reduce((sum, height) => sum + height, 0);
  const room = available * SUB_SHARE - collapsed * PANE_HEIGHT.collapsed;
  return available <= 0 || total <= room ? 1 : Math.max(0, room) / total;
}

interface PaneRecord {
  key: PaneEntry["key"];
  /** 版面要的高度（存檔值）。 */
  saved: number;
  /** 版面要的收合。 */
  asked: boolean;
  collapsed: boolean;
  /** 實際套到圖上的高度（可能因空間不足而縮小）。 */
  shown: number;
  order: number;
}

export interface PaneController {
  sync(sizes: readonly { key: PaneKey; size: PaneSize }[]): void;
  setState(key: PaneKey, state: "normal" | "collapsed" | "maximized"): void;
  maximized(): PaneKey | null;
  /** 容器高度改變：重新決定縮小的倍率。 */
  refit(): void;
  /** 重新掛載：新圖表上的副圖都是預設樣子，先前的紀錄作廢。 */
  reset(): void;
  /** 使用者拖完分隔線：高度有變的副圖與要存檔的值。 */
  dragged(): { key: PaneKey; height: number }[];
  /** DOM 節點所在的那一塊（不含座標軸）。 */
  at(target: Node): PaneKey | null;
}

export function createPanes(host: ChartHost, changed: () => void): PaneController {
  let records = new Map<string, PaneRecord>();
  let maximized: string | null = null;
  let scale = 1;
  const chart = () => host.view()?.chart ?? null;
  const optionsOf = (paneId: string) => chart()?.getPaneOptions(paneId) as PaneOptions | null | undefined;

  const paneIdOf = (key: PaneKey): string | null =>
    key.kind === "main" ? CANDLE : (host.panes().find((entry) => keyText(entry.key) === keyText(key))?.paneId ?? null);

  const apply = (): void => {
    const target = chart();
    if (!target) return;
    const all = [...records.values()];
    const open = all.filter(({ collapsed }) => !collapsed);
    scale = paneScale(open.map(({ saved }) => saved), all.length - open.length, target.getSize()?.height ?? 0);
    for (const [paneId, record] of records) {
      record.shown = record.collapsed ? PANE_HEIGHT.collapsed : Math.floor(record.saved * scale);
      target.setPaneOptions({
        id: paneId,
        state: paneId === maximized ? "maximize" : record.collapsed ? "minimize" : "normal",
        // 縮小顯示時可能低於下限
        minHeight: Math.min(PANE_HEIGHT.min, record.shown),
        height: record.shown,
        // 函式庫每次重排都會重建 DOM，順序沒變就不給
        ...(optionsOf(paneId)?.order !== record.order && { order: record.order }),
      });
    }
    target.setPaneOptions({ id: CANDLE, state: maximized === CANDLE ? "maximize" : "normal", minHeight: MAIN_MIN });
    changed();
  };

  return {
    sync(sizes) {
      const target = chart();
      if (!target) return;
      const wanted = new Map(sizes.map(({ key, size }) => [keyText(key), size]));
      const next = new Map<string, PaneRecord>();
      host.panes().forEach(({ key, paneId }, i) => {
        const size = wanted.get(keyText(key));
        const asked = size?.collapsed ?? false;
        const before = records.get(paneId);
        const collapsed = before && before.asked === asked ? before.collapsed : asked;
        next.set(paneId, { key, saved: clampHeight(size?.height ?? PANE_HEIGHT.normal), asked, collapsed, shown: before?.shown ?? 0, order: i + 1 });
      });
      // 剛拖完存檔的高度會原樣送回來：沒有別的改變就不重排，免得畫面再跳一次
      const same =
        next.size === records.size &&
        [...next].every(([paneId, pane]) => {
          const before = records.get(paneId);
          return before && before.saved === pane.saved && before.collapsed === pane.collapsed && before.order === pane.order;
        });
      records = next;
      const gone = maximized !== null && maximized !== CANDLE && !records.has(maximized);
      if (gone) maximized = null;
      if (!same || gone) apply();
    },
    setState(key, state) {
      const paneId = paneIdOf(key);
      if (paneId === null) return;
      const record = records.get(paneId);
      if (state === "maximized") maximized = paneId;
      // 還原時回到最大化之前的樣子：原本收合的仍收合
      else if (state === "normal" && maximized === paneId) maximized = null;
      else {
        if (maximized === paneId) maximized = null;
        if (record) record.collapsed = state === "collapsed";
      }
      apply();
    },
    maximized() {
      if (maximized === null) return null;
      return maximized === CANDLE ? { kind: "main" } : (records.get(maximized)?.key ?? null);
    },
    refit: apply,
    reset() {
      records = new Map();
      maximized = null;
    },
    dragged() {
      if (maximized !== null) return [];
      const moved = [...records].flatMap(([paneId, record]) => {
        const height = optionsOf(paneId)?.height ?? record.shown;
        if (record.collapsed || height === record.shown) return [];
        record.shown = height;
        // 縮小顯示時換回原尺寸再存，重新載入後比例才相同
        record.saved = clampHeight(height / scale);
        return [{ paneId, record }];
      });
      // 拖到範圍外的拉回來
      if (moved.some(({ record }) => Math.abs(record.shown - record.saved * scale) > 1)) apply();
      return moved.map(({ record }) => ({ key: record.key, height: record.saved }));
    },
    at(node) {
      const target = chart();
      if (!target) return null;
      const inside = (paneId: string): boolean => target.getDom(paneId, "main")?.contains(node) ?? false;
      if (inside(CANDLE)) return { kind: "main" };
      return [...records].find(([paneId]) => inside(paneId))?.[1].key ?? null;
    },
  };
}
