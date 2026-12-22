/**
 * 台股升降單位（tw-market-quant §3）。制度會變，故以生效日分段；依下單日查表。
 * 以「分」為整數運算，避免浮點雜訊。
 */
import type { SeriesMeta } from "../port";

export type TickRule = SeriesMeta["tick_rule"];

/** [價格上限（分，不含）, 跳動（分）] */
type Bands = readonly (readonly [number, number])[];

interface Schedule {
  from: string;
  bands: Bands;
}

const STOCK_BELOW_1000: Bands = [
  [1_000, 1],
  [5_000, 5],
  [10_000, 10],
  [50_000, 50],
  [100_000, 100],
];

/** 依生效日由舊到新。第一段自 2005-03-01 分級制起；更早的日期沿用第一段。 */
const SCHEDULES: Record<TickRule, readonly Schedule[]> = {
  stock: [
    { from: "2005-03-01", bands: [...STOCK_BELOW_1000, [Infinity, 500]] },
    // 2027-07-05 起千元以上股票的升降單位由 5 元改為 1 元
    { from: "2027-07-05", bands: [...STOCK_BELOW_1000, [Infinity, 100]] },
  ],
  etf: [
    {
      from: "2005-03-01",
      bands: [
        [5_000, 1],
        [Infinity, 5],
      ],
    },
  ],
};

function tickCents(cents: number, rule: TickRule, date: string): number {
  const schedules = SCHEDULES[rule];
  const schedule = [...schedules].reverse().find((s) => date >= s.from) ?? (schedules[0] as Schedule);
  const band = schedule.bands.find(([limit]) => cents < limit) as readonly [number, number];
  return band[1];
}

/** 該價位在 date 當日的跳動（元）。 */
export const tickSize = (price: number, rule: TickRule, date: string): number =>
  tickCents(Math.round(price * 100), rule, date) / 100;

const ROUND = {
  nearest: Math.round,
  // 0.1 分以下是浮點雜訊，不得因此多退一檔
  down: (ticks: number) => Math.floor(ticks + 1e-3),
  up: (ticks: number) => Math.ceil(ticks - 1e-3),
};

/** 吸附到最接近（或往下、往上）的檔位（元）；最低一檔為 0.01。 */
export function snapToTick(price: number, rule: TickRule, date: string, mode: keyof typeof ROUND = "nearest"): number {
  const cents = price * 100;
  const tick = tickCents(Math.round(cents), rule, date);
  return Math.max(tick, ROUND[mode](cents / tick) * tick) / 100;
}
