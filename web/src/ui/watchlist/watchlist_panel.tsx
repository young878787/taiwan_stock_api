/**
 * 觀察清單＋詳情卡。清單內 ↑↓／空白鍵切換標的、Alt+↑↓ 換位置、拖曳換序與跨分組。
 * asOf：重播的截止日，之後的行情與籌碼都不顯示；平常為 null。
 */
import { useEffect, useMemo, useRef } from "preact/hooks";

import type { Services } from "../services";
import { EmptyWatchlist } from "../shell/empty";
import { arrange, visibleQuote } from "./arrange";
import { DetailCard } from "./detail_card";
import { nudge, place } from "./edit";
import { ListHeader } from "./list_header";
import { MIN_DETAIL } from "./prefs";
import { ColumnHeads, Row, SectionHead } from "./rows";
import { useRowDrag } from "./use_row_drag";

function List({ services, asOf }: { services: Services; asOf: string | null }) {
  const { watchlists, quotes, watchPrefs, chart } = services;
  const list = watchlists.current.value;
  const { sort } = watchPrefs.value.value;
  const items = services.listed.value;
  const symbols = services.symbols.value;
  const requested = chart.requested.value;
  const scroller = useRef<HTMLDivElement>(null);

  const named = useMemo(() => new Map(symbols.map((s) => [s.symbol, s])), [symbols]);
  const groups = useMemo(() => (list ? arrange(list, sort, items, asOf) : []), [list, sort, items, asOf]);
  const latest = useMemo(() => {
    let last = "";
    for (const code of list?.symbols ?? []) {
      const date = visibleQuote(items.get(code), asOf)?.date ?? "";
      if (date > last) last = date;
    }
    return last;
  }, [list, items, asOf]);
  const { drag, start } = useRowDrag(scroller, sort === null, (symbol, to) => watchlists.update(place(symbol, to)));

  useEffect(() => quotes.want(list?.symbols ?? []), [quotes, list?.symbols]);
  useEffect(() => {
    const row = scroller.current?.querySelector(`li[data-symbol="${requested}"]`);
    row?.scrollIntoView({ block: "nearest" });
    // 用鍵盤在清單裡移動時，焦點跟著走
    if (row && document.activeElement?.closest(".watch-list li")) row.querySelector<HTMLElement>(".row-main")?.focus({ preventScroll: true });
  }, [requested]);

  const onKeyDown = (event: KeyboardEvent) => {
    const main = (event.target as HTMLElement).closest(".row-main");
    const symbol = main?.closest("li")?.dataset.symbol;
    const vertical = event.key === "ArrowDown" ? 1 : event.key === "ArrowUp" ? -1 : null;
    if (!symbol || event.ctrlKey || event.metaKey) return;
    if (event.altKey) {
      if (vertical === null || sort !== null) return;
      event.preventDefault();
      watchlists.update(nudge(symbol, vertical));
    } else if (vertical !== null || event.key === " ") {
      event.preventDefault();
      event.stopPropagation();
      services.stepSymbol(vertical ?? (event.shiftKey ? -1 : 1));
    }
  };

  if (!list || (list.symbols.length === 0 && !list.sections)) {
    return (
      <div class="watch-empty">
        <EmptyWatchlist services={services} />
      </div>
    );
  }
  return (
    <div class="watch-list" ref={scroller} onKeyDown={onKeyDown}>
      <ColumnHeads services={services} />
      {groups.map((group) => (
        <div key={group.id ?? ""} class="watch-group">
          {group.id !== null && <SectionHead services={services} group={{ ...group, id: group.id }} count={group.symbols.length} />}
          {!group.collapsed && (group.id !== null || group.symbols.length > 0) && (
            <ul class="watch-rows" aria-label={group.id === null ? "自選股" : group.name}>
              {group.symbols.map((code) => (
                <Row
                  key={code}
                  services={services}
                  symbol={code}
                  item={named.get(code)}
                  quote={items.get(code)}
                  latest={latest}
                  asOf={asOf}
                  section={group.id}
                  dragging={drag?.symbol === code}
                  onPointerDown={(event) => start(event, code)}
                />
              ))}
            </ul>
          )}
        </div>
      ))}
      {drag && <div class="drop-line" style={{ top: `${drag.line}px` }} />}
    </div>
  );
}

/** 清單與詳情卡之間的分隔：拖曳或 ↑↓ 調整詳情卡高度。 */
function Splitter({ services }: { services: Services }) {
  const { watchPrefs } = services;
  const height = watchPrefs.value.value.detailHeight;
  const root = useRef<HTMLDivElement>(null);
  const resize = (next: number) => {
    const room = (root.current?.parentElement?.clientHeight ?? Infinity) - 160;
    watchPrefs.set({ detailHeight: Math.round(Math.max(MIN_DETAIL, Math.min(room, next))) });
  };
  return (
    <div
      ref={root}
      class="splitter"
      role="separator"
      aria-orientation="horizontal"
      aria-label="調整詳情卡高度"
      aria-valuenow={height}
      tabIndex={0}
      onPointerDown={(event) => {
        const node = event.currentTarget;
        // 目前實際高度可能因視窗較矮而小於設定值
        const from = (node.nextElementSibling?.clientHeight ?? height) + event.clientY;
        node.setPointerCapture(event.pointerId);
        const move = (e: PointerEvent) => resize(from - e.clientY);
        node.addEventListener("pointermove", move);
        node.addEventListener("lostpointercapture", () => node.removeEventListener("pointermove", move), { once: true });
      }}
      onKeyDown={(event) => {
        const step = event.key === "ArrowUp" ? 24 : event.key === "ArrowDown" ? -24 : 0;
        if (step === 0) return;
        event.preventDefault();
        event.stopPropagation();
        resize(height + step);
      }}
    />
  );
}

export function WatchlistPanel({ services }: { services: Services }) {
  const asOf = services.chart.replay.date.value;
  const state = services.watchlists.state.value;
  const { volume, detailOpen, detailHeight } = services.watchPrefs.value.value;
  return (
    <div class={volume ? "watch with-volume" : "watch"}>
      {state === "ready" ? (
        <>
          <ListHeader services={services} />
          <List services={services} asOf={asOf} />
        </>
      ) : (
        <p class="muted watch-empty">{state === "loading" ? "讀取中…" : "自選清單無法載入"}</p>
      )}
      {services.quotes.failed.value && <p class="muted watch-note">行情更新失敗，顯示的可能是先前的資料</p>}
      {detailOpen && <Splitter services={services} />}
      <div class="detail-slot" style={detailOpen ? { height: `${detailHeight}px` } : undefined}>
        <DetailCard services={services} asOf={asOf} />
      </div>
    </div>
  );
}
