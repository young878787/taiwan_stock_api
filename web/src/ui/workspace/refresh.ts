/**
 * 看盤頁的資料何時重讀：回前景、伺服器恢復、資料換版合成一次判斷，每種資料最多重讀一次。
 * 看盤頁沒有顯示時先記著，切回來才讀。
 */
import { effect, untracked, type ReadonlySignal } from "@preact/signals";

import type { LoadState } from "./controller";

export interface RefreshTargets {
  /** 正在顯示看盤頁。 */
  active: ReadonlySignal<boolean>;
  /** 之後的讀取不再加入先前送出的請求。 */
  renew(): void;
  quotes: { settle(version: string | null, resumed: boolean): void };
  extras: { refresh(): void };
  intraday: { refresh(): void };
  chart: { load: ReadonlySignal<LoadState>; reopen(): void };
}

export function createRefresh({ active, renew, quotes, extras, intraday, chart }: RefreshTargets) {
  let version: string | null = null;
  let resumed = false;
  let recovered = false;
  let changed = false;

  const apply = (): void => {
    const renewed = recovered || changed;
    if (renewed) renew();
    quotes.settle(version, resumed || recovered);
    if (renewed) {
      extras.refresh();
      intraday.refresh();
    }
    // 沒換版時日K 不會變，只補沒載入成功的
    if (changed || (recovered && chart.load.peek().kind === "error")) chart.reopen();
    resumed = recovered = changed = false;
  };

  return {
    /** 分頁回到前景：等這一輪的狀態回來再決定要不要重讀。 */
    returned: (): void => void (resumed = true),
    /** 讀到系統狀態。回傳資料是否換版。 */
    settled(current: string | null, afterOutage: boolean): boolean {
      const newer = version !== null && current !== null && current !== version;
      version = current ?? version;
      recovered ||= afterOutage;
      changed ||= newer;
      if (active.peek()) apply();
      return newer;
    },
    /** 切回看盤頁時補讀；回傳停止函式。 */
    start: (): (() => void) =>
      effect(() => {
        if (active.value && (resumed || recovered || changed) && version !== null) untracked(apply);
      }),
  };
}
