/** 點除權息標記後的小卡。契約沒有股利金額，差額只能叫差額。 */
import type { FunctionComponent } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";

import { eventName } from "../../chart/model/extras/events";
import type { AdjustEvent } from "../../data";
import { formatPercent, formatPrice, formatSigned } from "../format/quote";
import type { Services } from "../services";

const GAP = 8;

interface Shown {
  events: readonly AdjustEvent[];
  at: { x: number; y: number };
}

export const EventCard: FunctionComponent<{ services: Services }> = ({ services }) => {
  const { chart } = services;
  const port = chart.port.value;
  const symbol = chart.shown.value?.symbol;
  const replaying = chart.replay.date.value;
  const interval = chart.interval.value;
  const [shown, setShown] = useState<Shown | null>(null);
  const [place, setPlace] = useState<{ left: number; top: number } | null>(null);
  const card = useRef<HTMLDivElement>(null);
  const opener = useRef<Element | null>(null);

  useEffect(() => {
    // 換標的、換週期、重播走動：小卡指的那根可能已經不在
    setShown(null);
    return port?.onMarkActivate((events, at) => {
      opener.current = document.activeElement;
      setShown({ events, at });
    });
  }, [port, symbol, replaying, interval]);

  useLayoutEffect(() => {
    const node = card.current;
    if (!shown || !node) return setPlace(null);
    const { width, height } = node.getBoundingClientRect();
    setPlace({
      left: Math.max(GAP, Math.min(shown.at.x - width / 2, window.innerWidth - width - GAP)),
      top: Math.max(GAP, shown.at.y - height - GAP),
    });
    node.focus();
    const onPointer = (event: PointerEvent) => {
      if (!node.contains(event.target as Node)) setShown(null);
    };
    document.addEventListener("pointerdown", onPointer, true);
    return () => document.removeEventListener("pointerdown", onPointer, true);
  }, [shown]);

  if (!shown) return null;
  const rule = chart.shown.value?.meta.tick_rule ?? "stock";
  return (
    <div
      ref={card}
      class="ext-card"
      role="dialog"
      aria-label="除權息"
      tabIndex={-1}
      style={place ? { left: `${place.left}px`, top: `${place.top}px` } : { left: 0, top: 0, opacity: 0 }}
      onKeyDown={(event) => {
        if (event.key !== "Escape") return;
        event.stopPropagation();
        setShown(null);
        if (opener.current instanceof HTMLElement && opener.current.isConnected) opener.current.focus();
      }}
    >
      {shown.events.map((event) => {
        const { ex_date: date, prev_close: before, ref_price: reference } = event;
        const gap = reference - before;
        return (
          <section key={date}>
            <h3>
              {date} <span class="badge">{eventName(event)}</span>
            </h3>
            <dl>
              <dt>前一日收盤</dt>
              <dd>{formatPrice(before, rule, date)}</dd>
              <dt>參考價</dt>
              <dd>{formatPrice(reference, rule, date)}</dd>
              <dt>差額</dt>
              <dd>
                {formatSigned(Math.round(gap * 100) / 100, rule, date, [before, reference])} ({formatPercent((gap / before) * 100)})
              </dd>
            </dl>
          </section>
        );
      })}
    </div>
  );
};
