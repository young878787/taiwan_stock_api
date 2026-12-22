/** 目前標的與最新一個交易日的行情（一律原始價，不受週期與復權切換影響）。 */
import { formatPercent, formatPrice, formatSigned, formatVolume } from "../format/quote";
import { MARKETS } from "../format/labels";
import type { Services } from "../services";

export function QuoteHeader({ services }: { services: Services }) {
  const { chart } = services;
  const requested = chart.requested.value;
  const shown = chart.shown.value?.symbol === requested ? chart.shown.value : null;
  const info = services.symbols.value.find((s) => s.symbol === requested);
  const meta = shown?.meta;
  const quote = shown?.quote;
  const rule = meta?.tick_rule ?? "stock";
  const date = quote?.date ?? "";
  const price = (value: number | null) => formatPrice(value, rule, date);

  return (
    <div class="quote" aria-label="最新行情">
      <h1>
        <span class="code">{requested}</span> <span>{meta?.name ?? info?.name ?? ""}</span>
      </h1>
      {meta && <span class="badge">{MARKETS[meta.market]}</span>}
      {info?.status === "delisted" && <span class="badge warn">已下市</span>}
      {quote && (
        <>
          <span class={`last ${quote.direction}`} data-testid="last-price">
            {price(quote.close)}
          </span>
          <span class={`change ${quote.direction}`} data-testid="change">
            {formatSigned(quote.change, rule, date, [quote.close, quote.base])} ({formatPercent(quote.changePct)})
          </span>
          <dl>
            <dt>開</dt>
            <dd>{price(quote.open)}</dd>
            <dt>高</dt>
            <dd>{price(quote.high)}</dd>
            <dt>低</dt>
            <dd>{price(quote.low)}</dd>
            <dt>量</dt>
            <dd>{formatVolume(quote.volumeShares)}</dd>
          </dl>
          <span class="muted">{date}</span>
          {quote.exDividend && <span class="badge warn">除權息日（漲跌以參考價 {price(quote.base)} 計）</span>}
          {meta?.provisional_volume_date === date && <span class="badge warn">量為暫值</span>}
          {shown?.offline && <span class="badge warn">離線快取</span>}
        </>
      )}
    </div>
  );
}
