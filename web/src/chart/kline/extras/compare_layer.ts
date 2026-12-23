/**
 * 比較標的：換算成「主標的基準收盤 × (1＋漲跌幅)」畫在主圖的價格軸上，百分比座標因此直接可比。
 * 基準是畫面最左一根（同 `percent_axis`），捲動時函式庫重建座標軸會重新讀取這裡的值。
 */
import { registerIndicator, type Chart, type Indicator, type IndicatorDrawParams } from "klinecharts";

import { compareBase, compareChange, compareCloses, type AlignedCloses, type CompareBase } from "../../model/extras/compare";
import { asDaily } from "../../model/intraday";
import type { CompareSeries, CrosshairInfo } from "../../port";
import { CANDLE, type ChartHost } from "../host";
import { firstVisible } from "./percent_axis";
import { strokeLine, type Dot } from "./polyline";

/** 第幾條線、第幾根 → 畫在價格軸上的值。 */
type Read = (line: number, index: number) => number | undefined;

/** 欄位是讀取時才算：函式庫每次重建座標軸都逐根讀欄位來決定上下界，基準變了不必整批重算。 */
class Row {
  constructor(
    private readonly read: Read,
    private readonly index: number,
  ) {}
  get c0() {
    return this.read(0, this.index);
  }
  get c1() {
    return this.read(1, this.index);
  }
  get c2() {
    return this.read(2, this.index);
  }
}

/** 函式庫會深層複製 extendData，所以只放函式。 */
interface Extend {
  read: Read;
  colors: () => string[];
}
type Instance = Indicator<Row, unknown, Extend>;

const NAME = "ks_compare";
const WIDTH = 1.75;

function draw({ ctx, chart, indicator, xAxis, yAxis }: IndicatorDrawParams<Row, unknown, Extend>): boolean {
  const { from, to } = chart.getVisibleRange();
  const { read, colors } = indicator.extendData;
  const count = indicator.result.length;
  colors().forEach((color, line) => {
    // 畫面外各多接一點，線才會連到邊緣
    let start = from - 1;
    while (start >= 0 && read(line, start) === undefined) start--;
    let end = to;
    while (end < count && read(line, end) === undefined) end++;
    const points: Dot[] = [];
    for (let i = Math.max(0, start); i < Math.min(count, end + 1); i++) {
      const value = read(line, i);
      if (value !== undefined) points.push({ x: xAxis.convertToPixel(i), y: yAxis.convertToPixel(value) });
    }
    strokeLine(ctx, [points], color, WIDTH);
  });
  return true;
}

let registered = false;
function register(): void {
  if (registered) return;
  registered = true;
  registerIndicator<Row, unknown, Extend>({
    name: NAME,
    series: "price",
    figures: ["c0", "c1", "c2"].map((key) => ({ key, type: "line" })),
    calc: (bars, indicator: Instance) => bars.map((_, i) => new Row(indicator.extendData.read, i)),
    draw,
  });
}

interface Line {
  item: CompareSeries;
  closes: AlignedCloses;
}

/** onBase：畫面最左一根變了，所有漲跌幅都要重取。 */
export function createCompareLayer(chart: Chart, host: ChartHost, onBase: () => void) {
  register();
  let items: readonly CompareSeries[] = [];
  let lines: Line[] = [];
  let revision = 0;
  let view: { from: number; to: number; main: number; bases: CompareBase[] } | null = null;

  /** 目前畫面的基準；範圍沒變就沿用。 */
  const current = () => {
    const from = firstVisible(chart);
    const { to } = chart.getVisibleRange();
    if (view?.from === from && view.to === to) return view;
    // 函式庫因座標軸變寬而移動畫面時不會發出範圍改變的通知，只能在這裡發現
    if (lines.length > 0) onBase();
    return (view = { from, to, main: host.bars()[from]?.close ?? NaN, bases: lines.map(({ closes }) => compareBase(closes, from, to)) });
  };

  const read: Read = (line, index) => {
    const { main, bases } = current();
    const [closes, base] = [lines[line]?.closes, bases[line]];
    const change = closes && base ? compareChange(closes, base, index) : null;
    return change === null || Number.isNaN(main) ? undefined : main * (1 + change);
  };

  const compute = () => {
    view = null;
    const context = { bars: host.bars(), interval: asDaily(host.interval()), adjust: host.adjust(), asOf: host.replayDate() };
    lines = items.filter(({ visible }) => visible !== false).map((item) => ({ item, closes: compareCloses(item, context) }));
  };

  const sync = () => {
    compute();
    if (lines.length === 0) return void chart.removeIndicator({ id: NAME });
    const extendData: Extend = { read, colors: () => lines.map(({ item }) => item.color) };
    // 參數有變函式庫才會重算
    const update = { name: NAME, id: NAME, calcParams: [++revision] };
    if (chart.getIndicators({ id: NAME }).length > 0) chart.overrideIndicator(update);
    else chart.createIndicator({ ...update, paneId: CANDLE, extendData }, true);
  };

  return {
    sync,
    set(next: readonly CompareSeries[]): void {
      items = next;
      sync();
    },
    /** K 棒由函式庫追加，會自己觸發重算；這裡只更新數值。 */
    advance: compute,
    valuesAt(index: number): NonNullable<CrosshairInfo["compare"]> {
      const { bases } = current();
      return lines.map(({ item: { symbol, color }, closes }, i) => {
        const base = bases[i] as CompareBase;
        const change = compareChange(closes, base, index);
        const close = closes.close[index] ?? NaN;
        return {
          symbol,
          color,
          changePct: change === null ? null : change * 100,
          close: Number.isNaN(close) ? null : close,
          since: base.since === null ? null : (host.bars()[base.since]?.date ?? null),
        };
      });
    },
  };
}
