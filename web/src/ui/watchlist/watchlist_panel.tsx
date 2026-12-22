/** 自選股：多清單、加入目前標的、移除、排序。改動套在伺服器最新版本上（見 doc_store）。 */
import type { Services } from "../services";
import { addSymbol, moveSymbol, newWatchlist, removeSymbol } from "../state/defaults";
import { NamedMenu } from "../common/named_menu";

export function WatchlistPanel({ services }: { services: Services }) {
  const { watchlists, chart } = services;
  const list = watchlists.current.value;
  const symbol = chart.requested.value;
  const names = new Map(services.symbols.value.map((s) => [s.symbol, s.name]));
  const state = watchlists.state.value;

  if (state !== "ready") return <p class="muted">{state === "loading" ? "讀取中…" : "自選清單無法載入"}</p>;

  const add = () => {
    if (list) watchlists.update(addSymbol(symbol));
    else watchlists.create(newWatchlist("自選", [symbol]));
  };

  return (
    <div class="watchlist">
      <NamedMenu
        kind="清單"
        items={watchlists.items.value}
        selectedId={watchlists.selectedId.value}
        canRemove
        onSelect={watchlists.select}
        onCreate={(name) => watchlists.create(newWatchlist(name))}
        onRename={(name) => watchlists.update((doc) => (doc.name === name ? doc : { ...doc, name }))}
        onRemove={(id) => void watchlists.remove(id)}
      />
      <button type="button" class="wide" disabled={list?.symbols.includes(symbol)} onClick={add}>
        {list?.symbols.includes(symbol) ? `${symbol} 已在清單中` : `加入 ${symbol}`}
      </button>
      {list && list.symbols.length > 0 ? (
        <ul class="rows" aria-label="自選股">
          {list.symbols.map((code, i) => (
            <li key={code} data-symbol={code}>
              <button type="button" class="row-main" aria-current={code === symbol} onClick={() => services.openSymbol(code)}>
                <span class="code">{code}</span>
                <span>{names.get(code) ?? ""}</span>
              </button>
              <button type="button" aria-label={`上移 ${code}`} disabled={i === 0} onClick={() => watchlists.update(moveSymbol(code, -1))}>
                ↑
              </button>
              <button
                type="button"
                aria-label={`下移 ${code}`}
                disabled={i === list.symbols.length - 1}
                onClick={() => watchlists.update(moveSymbol(code, 1))}
              >
                ↓
              </button>
              <button type="button" aria-label={`移除 ${code}`} onClick={() => watchlists.update(removeSymbol(code))}>
                ×
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p class="muted">尚無自選股</p>
      )}
    </div>
  );
}
