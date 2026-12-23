/** 圖表狀態的兩個衍生值：給讀屏的文字摘要、十字線是否停在圖上。 */
import { useEffect, useMemo, useRef, useState } from "preact/hooks";

import type { CrosshairInfo } from "../../chart";
import { timeText } from "../../chart/model/intraday";
import { INTERVALS } from "../format/labels";
import { formatNumber, formatPercent, formatPrice } from "../format/quote";
import type { Services } from "../services";
import type { Shown } from "../workspace/controller";

/** 「2330 台積電 日 K，2026-12-17 收 1,085，漲 0.93%」 */
export function summaryOf({ symbol, meta }: Pick<Shown, "symbol" | "meta">, interval: string, latest: CrosshairInfo, forward: boolean): string {
  const { bar, changePct } = latest;
  const close = forward ? formatNumber(bar.close, 2) : formatPrice(bar.close, meta.tick_rule, bar.date);
  const change = changePct === null ? "" : changePct === 0 ? "，平盤" : `，${changePct > 0 ? "漲" : "跌"} ${formatPercent(Math.abs(changePct)).replace("+", "")}`;
  return `${symbol} ${meta.name} ${INTERVALS.find(([id]) => id === interval)?.[1] ?? ""} K，${timeText(bar.date)} 收 ${close}${change}`;
}

/** 只在換標的、換週期、進出重播或重播往回跳時更新：逐根前進不必更新，往回不更新則會念出未來的收盤。 */
export function useSummary({ chart, layouts }: Services, ready: boolean): string {
  const shown = chart.shown.value;
  const interval = chart.interval.value;
  const date = chart.replay.date.value;
  const earliest = useRef<string | null>(null);
  earliest.current = date && earliest.current && earliest.current < date ? earliest.current : date;
  return useMemo(() => {
    const latest = ready ? chart.port.peek()?.getLatest() : null;
    return latest && shown ? summaryOf(shown, interval, latest, layouts.current.peek()?.adjust === "forward") : "圖表載入中";
  }, [ready, shown?.symbol, interval, earliest.current]);
}

/** 手機長按時圖例改成頂端一行，靠這個判斷。 */
export function useInspecting({ chart }: Services): boolean {
  const [on, setOn] = useState(false);
  const port = chart.port.value;
  useEffect(() => port?.onCrosshair((info) => setOn(info !== null)), [port]);
  return on;
}
