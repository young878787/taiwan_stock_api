/** 目前標的的詳情卡。數字一律出自 detail.ts；asOf 有值時不顯示之後的資料。缺值顯示「—」並標資料日期。 */
import { ChevronDown, ChevronUp, Star } from "lucide-preact";
import { useMemo } from "preact/hooks";

import { ICON, IconButton } from "../common/icon_button";
import { SymbolIcon } from "../common/symbol_line";
import { MARKETS } from "../format/labels";
import { directionOf, formatNumber, formatPercent, formatPrice, formatSigned, formatVolume, MISSING } from "../format/quote";
import type { Services } from "../services";
import type { Shown } from "../workspace/controller";
import { capDate, capUsable, detailOf, formatCap, institutionalFlows, marginFlows, type Detail, type FlowTable } from "./detail";
import { MiniBars, RangeMeter } from "./meters";
import { useChips, useMarketCap } from "./use_detail";

const DAYS = 5;
const lots = (shares: number | null | undefined, signed: boolean) => formatNumber(shares == null ? null : shares / 1000, 0, signed);

function Flows({ title, table, quoteDate, balance, state }: { title: string; table: FlowTable; quoteDate: string; balance: boolean; state: string }) {
  return (
    <table class="flows">
      <caption>
        {title}
        <span class="muted">
          （張）
          {table.date ?? (state === "loading" ? "讀取中…" : state === "failed" ? "讀取失敗" : "無資料")}
        </span>
        {table.date !== null && table.date !== quoteDate && <span class="badge warn">非最新交易日</span>}
      </caption>
      <thead>
        <tr class="muted">
          <th scope="col" />
          <th scope="col">近 {DAYS} 日</th>
          {balance && <th scope="col">餘額</th>}
          <th scope="col">{balance ? "增減" : "買賣超"}</th>
        </tr>
      </thead>
      <tbody>
        {table.rows.map((flow) => {
          const latest = flow.days.at(-1)?.value ?? null;
          return (
            <tr key={flow.name}>
              <th scope="row">{flow.name}</th>
              <td>
                <MiniBars flow={flow} slots={DAYS} />
              </td>
              {balance && <td>{lots(flow.balance, false)}</td>}
              <td class={directionOf(latest)}>{lots(latest, true)}</td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function MarketCap({ services, symbol, version, quoteDate, asOf }: { services: Services; symbol: string; version: string; quoteDate: string; asOf: string | null }) {
  const latest = useMarketCap(services.marketCap, version, capDate(asOf));
  const cap = latest && capUsable(latest.as_of, quoteDate, asOf) ? latest : null;
  const item = cap?.items.find((i) => i.symbol === symbol);
  return (
    <div>
      <dt>市值</dt>
      {item && cap ? (
        <dd title={`${item.price_date} 收盤 × ${cap.as_of} 發行股數；只排上市櫃普通股`}>
          {formatCap(item.market_cap_twd)}
          <span class="muted">
            {" "}
            第 {item.rank} 名・{cap.as_of}
          </span>
        </dd>
      ) : (
        <dd title={cap ? `不在 ${cap.as_of} 市值前 ${cap.items.length} 名` : latest ? `最近的市值快照是 ${asOf === null || latest.as_of <= asOf ? latest.as_of : "之後的日期"}，不能代表目前` : "沒有可用的發行股數資料"}>{MISSING}</dd>
      )}
    </div>
  );
}

function Body({ services, shown, detail, asOf }: { services: Services; shown: Shown; detail: Detail; asOf: string | null }) {
  const { meta } = shown;
  const { quote } = detail;
  const chips = useChips(services.api, shown.symbol, meta.last_date ?? quote.date, meta.data_version, asOf);
  const price = (value: number | null) => formatPrice(value, meta.tick_rule, quote.date);
  // 前復權價不落在升降單位上，固定兩位
  const adjusted = (value: number) => formatNumber(value, 2);
  return (
    <div class="detail-body">
      <p class="detail-price">
        <strong data-testid="detail-close">{price(quote.close)}</strong>
        <span class={quote.direction}>
          {formatSigned(quote.change, meta.tick_rule, quote.date, [quote.close, quote.base])}（{formatPercent(quote.changePct)}）
        </span>
        {quote.exDividend && (
          <span class="badge" title={`漲跌以除權息參考價 ${price(quote.base)} 計算`}>
            除權息
          </span>
        )}
      </p>
      <p class="muted" data-testid="detail-date">
        {quote.date} {shown.liveAt !== null && asOf === null ? `盤中 ${shown.liveAt}` : "收盤"}{quote.close === null && "・當日無成交"}
      </p>
      <dl class="facts">
        <div>
          <dt>成交量</dt>
          <dd>
            {formatVolume(quote.volumeShares)}
            {detail.provisional && (
              <span class="muted" title="盤後定價與零股尚未併入">
                （暫）
              </span>
            )}
          </dd>
        </div>
        <div title="當日成交量 ÷ 前 30 個交易日平均（不含當日）">
          <dt>量比（30 日均量）</dt>
          <dd>{detail.volumeRatio === null ? MISSING : `${detail.volumeRatio.toFixed(2)} 倍`}</dd>
        </div>
        <MarketCap services={services} symbol={shown.symbol} version={meta.data_version} quoteDate={quote.date} asOf={asOf} />
      </dl>
      <RangeMeter label="當日區間" note="原始價" range={detail.day} format={price} />
      <RangeMeter
        label="52 週區間"
        note={detail.yearSince ? `前復權・${detail.yearSince} 起` : "前復權"}
        range={detail.year}
        format={adjusted}
      />
      <Flows title="三大法人" table={institutionalFlows(chips.institutional, asOf)} quoteDate={quote.date} balance={false} state={chips.state} />
      <Flows title="融資融券" table={marginFlows(chips.margin, asOf)} quoteDate={quote.date} balance state={chips.state} />
    </div>
  );
}

export function DetailCard({ services, asOf }: { services: Services; asOf: string | null }) {
  const symbol = services.chart.requested.value;
  const shown = services.chart.shown.value;
  const ready = shown?.symbol === symbol ? shown : null;
  const detail = useMemo(() => ready && detailOf(ready, asOf), [ready, asOf]);
  const listed = services.symbols.value.find((s) => s.symbol === symbol);
  const { detailOpen: open } = services.watchPrefs.value.value;
  const name = ready?.meta.name ?? listed?.name ?? "";
  const industry = ready?.meta.industry ?? listed?.industry;
  const market = ready?.meta.market ?? listed?.market;
  const watched = services.watchlists.current.value?.symbols.includes(symbol) ?? false;

  return (
    <section class="detail" aria-label="標的詳情">
      <header>
        <SymbolIcon symbol={symbol} name={name} />
        <span class="symbol-text">
          <span>
            {name} <span class="muted">{symbol}</span>
          </span>
          <span class="muted">{[market && MARKETS[market], industry, listed?.status === "delisted" && "已下市"].filter(Boolean).join("・")}</span>
        </span>
        <IconButton
          label={watched ? "移出自選" : "加入自選"}
          class={watched ? "watched" : ""}
          disabled={services.watchlists.state.value !== "ready"}
          onClick={() => services.toggleWatched(symbol)}
        >
          <Star {...ICON} />
        </IconButton>
        <IconButton label={open ? "收合詳情" : "展開詳情"} aria-expanded={open} onClick={() => services.watchPrefs.set({ detailOpen: !open })}>
          {open ? <ChevronDown {...ICON} /> : <ChevronUp {...ICON} />}
        </IconButton>
      </header>
      {open &&
        (ready && detail ? (
          <Body services={services} shown={ready} detail={detail} asOf={asOf} />
        ) : (
          <p class="muted detail-body">{ready || services.chart.load.value.kind === "error" ? "沒有可顯示的資料" : "讀取中…"}</p>
        ))}
    </section>
  );
}
