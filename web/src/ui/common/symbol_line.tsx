/** 標的的共同樣子：色塊圖示、代碼、名稱；搜尋結果另列市場與產業。 */
import type { ComponentChildren } from "preact";

import { MARKETS } from "../format/labels";
import type { SymbolItem } from "../state/symbol_search";
import { iconColor } from "./icon_color";

export function SymbolIcon({ symbol, name }: { symbol: string; name: string }) {
  return (
    <span class="symbol-icon" style={{ background: iconColor(symbol) }} aria-hidden="true">
      {[...(name || symbol)][0]}
    </span>
  );
}

export function SymbolLine({ item, children }: { item: SymbolItem; children?: ComponentChildren }) {
  return (
    <>
      <SymbolIcon symbol={item.symbol} name={item.name} />
      <span class="symbol-text">
        <span>
          <span class="code">{item.symbol}</span> {item.name}
        </span>
        <span class="muted">
          {MARKETS[item.market]}
          {item.industry && `・${item.industry}`}
          {item.status === "delisted" && "・已下市"}
          {item.status === "suspended" && "・停牌"}
        </span>
      </span>
      {children}
    </>
  );
}
