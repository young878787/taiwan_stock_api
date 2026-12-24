/**
 * 圖表左上角的圖例：標的、開高低收量、漲跌，以及各指標的值與隱藏／設定／移除。
 * 十字線在圖上時顯示那一根，否則顯示最後一根。
 */
import { Eye, EyeOff, Settings2, X } from "lucide-preact";

import { useState } from "preact/hooks";

import type { CrosshairInfo } from "../../chart";
import { timeText } from "../../chart/model/intraday";
import type { Layout } from "../../data";
import { catalog, inShares } from "../../indicators/catalog";
import { IconButton } from "../common/icon_button";
import { isNarrow } from "../common/narrow";
import { ADJUSTS, CHIPS_NAMES, indicatorName, INTERVALS, MARKETS } from "../format/labels";
import { directionOf, formatNumber, formatPercent, formatPrice, formatSigned, formatVolume } from "../format/quote";
import { ChipsLegend } from "../extras/chips_legend";
import { CompareLegend } from "../extras/compare_legend";
import { openIndicatorSettings } from "../indicators/entry";
import { PaneButtons } from "../nav/pane_buttons";
import { useViewState } from "../nav/use_view";
import type { Services } from "../services";
import { replaceIndicator } from "../state/layout_edit";

/** 主圖上的指標超過這個數目時，其餘先收起來，免得蓋住 K 棒。 */
const MAX_ROWS = 6;
const SMALL = { size: 14, strokeWidth: 1.75, "aria-hidden": true } as const;

function Headline({ services, info }: { services: Services; info: CrosshairInfo | null }) {
  const { chart } = services;
  const symbol = chart.requested.value;
  const shown = chart.shown.value?.symbol === symbol ? chart.shown.value : null;
  const listed = services.symbols.value.find((s) => s.symbol === symbol);
  const layout = services.layouts.current.value;
  const meta = shown?.meta;
  const replaying = chart.replay.date.value;
  const rule = meta?.tick_rule ?? "stock";
  const bar = info?.bar;
  const price = (value: number | null) => formatPrice(value, rule, bar?.date ?? "");
  const tone = directionOf(info?.change ?? null);
  // 前復權的價格不落在升降單位上，固定兩位
  const cell = (value: number) => (layout?.adjust === "forward" ? value.toFixed(2) : price(value));

  return (
    <div class="legend-main">
      <h1>
        <span class="code">{symbol}</span> <span>{meta?.name ?? listed?.name ?? ""}</span>
      </h1>
      <span class="muted">
        {INTERVALS.find(([id]) => id === layout?.interval)?.[1]}
        {layout?.adjust === "forward" && `・${ADJUSTS[1][1]}`}
        {meta && `・${MARKETS[meta.market]}`}
      </span>
      {replaying && (
        <span class="replay-badge" data-testid="replay-badge">
          重播中 {replaying}
        </span>
      )}
      {/* 重播時不透露這檔後來下市 */}
      {listed?.status === "delisted" && !replaying && <span class="badge warn">已下市</span>}
      {bar && info && (
        <>
          <span class="muted" data-testid="legend-date">
            {timeText(bar.date)}
          </span>
          <dl class={tone}>
            <dt>開</dt>
            <dd>{cell(bar.open)}</dd>
            <dt>高</dt>
            <dd>{cell(bar.high)}</dd>
            <dt>低</dt>
            <dd>{cell(bar.low)}</dd>
            <dt>收</dt>
            <dd data-testid="last-price">{cell(bar.close)}</dd>
          </dl>
          <span class={`change ${tone}`} data-testid="change">
            {layout?.adjust === "forward"
              ? formatNumber(info.change, 2, true)
              : formatSigned(info.change, rule, bar.date, [bar.close, info.base])}{" "}
            ({formatPercent(info.changePct)})
          </span>
          {info.exDividend && (
            <span class="badge" title="漲跌以除權息參考價為基準">
              除權息 參考價 {price(info.base)}
            </span>
          )}
          {bar.incomplete && (
            <span class="badge warn" title="這根期間行情有缺漏，高低與量可能不足">
              不完整
            </span>
          )}
          {bar.provisional && <span class="badge warn">量為暫值</span>}
          {shown?.offline && <span class="badge warn">離線快取</span>}
        </>
      )}
    </div>
  );
}

type Item = Layout["indicators"][number];

function IndicatorRow(props: { services: Services; item: Item; index: number; values: CrosshairInfo["indicators"][number] | undefined; onSettings: () => void }) {
  const { services, item, index, values } = props;
  const spec = catalog.indicators.find((s) => s.id === item.id);
  const visible = item.visible ?? true;
  const name = indicatorName(item);
    return (
    <div class={visible ? "legend-row" : "legend-row off"}>
      {/* 單擊只選取（焦點停在這一列，操作鈕就留著），雙擊才開設定 */}
      {isNarrow() ? (
        <span class="legend-name">{name}</span>
      ) : (
        <button type="button" class="legend-name nav-legend-name" title={`${name}（雙擊開啟設定）`} onClick={(e) => e.currentTarget.focus()} onDblClick={props.onSettings}>
          {name}
        </button>
      )}
      {visible &&
        values &&
        spec?.outputs.map(({ name: output }) => (
          <span key={output} style={{ color: values.colors[output] }}>
            {inShares(spec) ? formatVolume(values.values[output] ?? null) : formatNumber(values.values[output] ?? null, 2)}
          </span>
        ))}
      <span class="legend-actions">
        <IconButton label={`${visible ? "隱藏" : "顯示"} ${name}`} onClick={() => services.layouts.update(replaceIndicator(item, { ...item, visible: !visible }, index))}>
          {visible ? <Eye {...SMALL} /> : <EyeOff {...SMALL} />}
        </IconButton>
        <IconButton label={`設定 ${name}`} onClick={props.onSettings}>
          <Settings2 {...SMALL} />
        </IconButton>
        <IconButton label={`移除 ${name}`} onClick={() => services.removals.indicator(item, index, name)}>
          <X {...SMALL} />
        </IconButton>
      </span>
    </div>
  );
}

export function Legend({ services }: { services: Services }) {
  const { chart, layouts } = services;
  const { info, panes } = chart.legend.value;
  // 設定對話框預覽中：名稱與數值跟著圖上的參數
  const items = services.preview.value ?? layouts.current.value?.indicators ?? [];
  const row = (item: Item, index: number) => (
    <IndicatorRow
      key={`${index}-${item.id}`}
      services={services}
      item={item}
      index={index}
      values={info?.indicators.find((i) => i.index === index)}
      onSettings={() => openIndicatorSettings(services, index)}
    />
  );
  const view = useViewState(services);
  const [expanded, setExpanded] = useState(false);
  /** 某個副圖最大化時主圖不在畫面上，它的圖例也收起來。 */
  const hidden = view?.maximized != null && view.maximized.kind !== "main";
  const inPane = new Map(panes.flatMap((pane) => (pane.key.kind === "indicator" ? [[pane.key.index, pane] as const] : [])));
  const volume = info?.bar.volumeShares;
  const onMain = items.flatMap((item, index) => (inPane.has(index) ? [] : [{ item, index }]));
  const rest = onMain.length - MAX_ROWS;
  return (
    <>
      <div class="legend" aria-label="最新行情" hidden={hidden}>
        <Headline services={services} info={info} />
        {info && (
          <div class="legend-row">
            <span class="legend-name">量</span>
            <span>{formatVolume(volume === undefined || Number.isNaN(volume) ? null : volume)}</span>
          </div>
        )}
        {(expanded ? onMain : onMain.slice(0, MAX_ROWS)).map(({ item, index }) => row(item, index))}
        {rest > 0 && (
          <button type="button" class="nav-more" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
            {expanded ? "收起" : `其餘 ${rest} 個指標`}
          </button>
        )}
        <CompareLegend services={services} info={info} />
      </div>
      {items.map((item, index) => {
        const pane = inPane.get(index);
        // 別的副圖最大化時高度為 0
        return pane === undefined || pane.height <= 0 ? null : (
          <div key={`pane-${index}`} class="legend" style={{ top: `${pane.top + (item.pane?.collapsed && !hidden ? 3 : 4)}px` }}>
            {row(item, index)}
          </div>
        );
      })}
      {panes.map((pane) => pane.key.kind === "chips" && pane.height > 0 && <ChipsLegend key={pane.key.chips} services={services} pane={pane} info={info} />)}
      {panes.map((pane) => {
        const item = pane.key.kind === "indicator" ? items[pane.key.index] : undefined;
        const name = item ? indicatorName(item) : pane.key.kind === "chips" ? CHIPS_NAMES[pane.key.chips] : "";
        return <PaneButtons key={JSON.stringify(pane.key)} services={services} pane={pane} name={name} />;
      })}
    </>
  );
}
