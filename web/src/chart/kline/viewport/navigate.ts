/** 水平方向的導覽：平移、縮放、跳到日期、容納區間。K 棒只取 host.bars()，重播中自然到重播日為止。 */
import { CANDLE, type ChartHost } from "../host";

/** 棒寬上下限（同 adapter 的 barSpaceLimit）；函式庫對超出的值整個忽略，要先夾好，再留一點浮點誤差。 */
const BAR_SPACE = { min: 1 + 1e-9, max: 100 - 1e-9 };
const GLIDE_MS = 200;

const clamp = (value: number, low: number, high: number): number => Math.min(high, Math.max(low, value));

export interface Navigator {
  scrollBars(count: number): void;
  scrollBy(pixels: number): void;
  zoomBy(factor: number): void;
  toLatest(animate: boolean): void;
  toEarliest(): void;
  /** 棒寬與位置回到掛載時的預設。 */
  reset(): void;
  /** 該日所在的那根置中；回傳它是第幾根。每次重新定位都呼叫 placed。 */
  center(date: string, placed: (index: number) => void): number | null;
  between(from: string, to: string): { fits: boolean } | null;
  /** 停止進行中的滑動。 */
  cancel(): void;
}

export function createNavigator(host: ChartHost): Navigator {
  const view = host.view();
  if (!view) throw new Error("圖表尚未掛載");
  const { chart } = view;
  const initial = { bar: chart.getBarSpace().bar, offset: chart.getOffsetRightDistance() };
  let frame = 0;
  /** 每次導覽換一個號碼：版面算完後的第二次定位據此得知自己已經過時。 */
  let turn = 0;

  const width = (): number => chart.getSize(CANDLE, "main")?.width ?? 0;
  const count = (): number => host.bars().length;
  const xOf = (dataIndex: number): number => (chart.convertToPixel({ dataIndex }, { paneId: CANDLE }) as { x?: number }).x ?? 0;
  const cancel = (): void => {
    turn++;
    cancelAnimationFrame(frame);
    frame = 0;
  };
  const scrollBy = (pixels: number): void => {
    cancel();
    chart.scrollByDistance(pixels);
  };

  /**
   * 先定位一次；價格位數變了，價格軸的寬度會在函式庫排版（微任務）後改變，圖寬不同時再定位一次。
   */
  const place = (locate: () => void): void => {
    cancel();
    const mine = turn;
    const before = width();
    locate();
    void Promise.resolve().then(() => {
      if (mine === turn && host.view()?.chart === chart && width() !== before) locate();
    });
  };

  const latest = (): void => void chart.setOffsetRightDistance(initial.offset);
  /**
   * 讓第 index 根的左緣（可帶小數）落在圖的右緣。函式庫的座標換算會取整到像素，
   * 棒寬很小時會差一根，所以從確知的位置（最新）換算位移。
   */
  const alignRight = (index: number): void => {
    latest();
    chart.scrollByDistance(initial.offset - (index - count()) * chart.getBarSpace().bar);
  };
  const visible = (): number => width() / chart.getBarSpace().bar;

  /** 逐格走掉剩下距離的一部分：滑到一半換標的或收到新資料，終點仍是當時的最後一根。 */
  const glide = (): void => {
    cancel();
    const start = performance.now();
    let left = 1;
    const step = (now: number): void => {
      if (host.view()?.chart !== chart) return;
      const next = (1 - clamp((now - start) / GLIDE_MS, 0, 1)) ** 3;
      if (next === 0) return latest();
      const target = width() - initial.offset - chart.getBarSpace().halfBar;
      chart.scrollByDistance((target - xOf(count() - 1)) * (1 - next / left));
      left = next;
      frame = requestAnimationFrame(step);
    };
    frame = requestAnimationFrame(step);
  };

  const indexOf = (date: string): number => clamp(host.timeline().indexOf(date), 0, count() - 1);

  return {
    cancel,
    scrollBy,
    scrollBars: (bars) => scrollBy(-bars * chart.getBarSpace().bar),
    zoomBy(factor) {
      if (count() === 0) return;
      cancel();
      const { bar } = chart.getBarSpace();
      const last = Math.min(chart.getVisibleRange().to, count()) - 1;
      chart.zoomAtCoordinate(clamp(bar * factor, BAR_SPACE.min, BAR_SPACE.max) / bar, { x: Math.min(xOf(last), width()), y: 0 });
    },
    toLatest(animate) {
      if (animate && count() > 0) return glide();
      cancel();
      latest();
    },
    toEarliest: () => count() > 0 && place(() => alignRight(visible())),
    reset() {
      cancel();
      chart.setBarSpace(initial.bar);
      latest();
    },
    center(date, placed) {
      if (count() === 0) return null;
      const index = indexOf(date);
      place(() => {
        alignRight(index + 0.5 + visible() / 2);
        placed(index);
      });
      return index;
    },
    between(from, to) {
      const bars = host.bars();
      const end = indexOf(to);
      // 起日是假日時從下一個交易日開始，不把區間外的那根算進來
      const first = bars.findIndex(({ date }) => date >= from);
      if (first < 0 || width() <= 0) return null;
      const start = Math.min(first, end);
      const wanted = (): number => width() / (end - start + 1);
      const fits = wanted() >= 1;
      place(() => {
        chart.setBarSpace(clamp(wanted(), BAR_SPACE.min, BAR_SPACE.max));
        // 區間太短、放大到上限仍有空白時置中；其餘讓迄日貼齊右緣（少一點點，函式庫才不會把下一根也算進可見範圍）
        alignRight(wanted() > BAR_SPACE.max ? (start + end + 1 + visible()) / 2 : end + 0.99);
      });
      return { fits };
    },
  };
}
