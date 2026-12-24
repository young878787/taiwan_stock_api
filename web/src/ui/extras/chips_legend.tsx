/** 籌碼副圖的圖例：序列切換、該日全部序列的值、隱藏與移除；沒有資料、載入中與失敗時的說明。 */
import { Eye, EyeOff, X } from "lucide-preact";
import type { FunctionComponent } from "preact";

import type { ChipsKind, ChipsSeries, CrosshairInfo, PaneView } from "../../chart";
import { CHIPS_SERIES } from "../../chart/model/extras/chips";
import { IconButton } from "../common/icon_button";
import { isNarrow } from "../common/narrow";
import { CHIPS_NAMES } from "../format/labels";
import { directionOf, formatNumber, MISSING } from "../format/quote";
import type { Services } from "../services";
import type { ChipsItem } from "./edits";

const SMALL = { size: 14, strokeWidth: 1.75, "aria-hidden": true } as const;
/** 收合後放不下說明文字。 */
const NOTE_HEIGHT = 56;

export const SERIES_NAMES: Record<ChipsSeries, string> = {
  total: "合計",
  foreign: "外資",
  investment_trust: "投信",
  dealer: "自營商",
  margin_balance: "融資餘額",
  short_balance: "融券餘額",
  short_ratio: "券資比",
};

/** 股 → 張（四捨五入，買賣超帶正負號）；券資比兩位小數。 */
export function chipsText(series: ChipsSeries, value: number | null | undefined, signed: boolean): string {
  if (value === null || value === undefined) return MISSING;
  if (series === "short_ratio") return `${value.toFixed(2)}%`;
  // + 0：避免 -0
  return formatNumber(Math.round(value / 1000) + 0, 0, signed);
}

/** 說明文字；有資料時為 null。 */
export function chipsNote(kind: ChipsKind, state: string | undefined, symbol: string): string | null {
  if (state === "empty") return `${symbol} 沒有${CHIPS_NAMES[kind]}資料`;
  if (state === "loading") return "載入中…";
  return state === "error" ? "載入失敗" : null;
}

/** 選副圖畫哪個序列；圖例與側欄共用。 */
export function SeriesSelect({ services, item }: { services: Services; item: ChipsItem }) {
  return (
    <select
      aria-label={`${CHIPS_NAMES[item.kind]}的序列`}
      value={item.series}
      onChange={(event) => services.extras.patchChips(item.kind, { series: event.currentTarget.value as ChipsSeries })}
    >
      {CHIPS_SERIES[item.kind].map((series) => (
        <option key={series} value={series}>
          {SERIES_NAMES[series]}
        </option>
      ))}
    </select>
  );
}

export const ChipsLegend: FunctionComponent<{ services: Services; pane: PaneView; info: CrosshairInfo | null }> = ({ services, pane, info }) => {
  const { extras, chart, layouts } = services;
  if (pane.key.kind !== "chips") return null;
  const kind = pane.key.chips;
  const item = layouts.current.value?.chips?.find((c) => c.kind === kind);
  if (!item) return null;
  const visible = item.visible ?? true;
  const name = CHIPS_NAMES[kind];
  const row = info?.chips?.find((c) => c.kind === kind);
  const state = extras.chips.value[kind];
  const note = chipsNote(kind, state, chart.shown.value?.symbol ?? "");
  const signed = kind === "institutional";
  const value = row?.values[item.series] ?? null;
  const narrow = isNarrow();
  const shown: readonly ChipsSeries[] = narrow ? [item.series] : CHIPS_SERIES[kind];
  return (
    <>
      <div class="legend" style={{ top: `${pane.top + 4}px` }}>
        <div class={visible ? "legend-row ext-chips" : "legend-row ext-chips off"} data-testid={`chips-${kind}`}>
          <span class="legend-name">{name}</span>
          {!narrow && <SeriesSelect services={services} item={item} />}
          {visible && state === "ready" && row && (
            <>
              {shown.map((series) => (
                <span key={series} class="ext-value">
                  <span class="muted">{SERIES_NAMES[series]}</span>{" "}
                  <span class={signed ? directionOf(row.values[series] ?? null) : undefined}>{chipsText(series, row.values[series], signed)}</span>
                  {series !== "short_ratio" && series === shown.filter((s) => s !== "short_ratio").at(-1) && " 張"}
                </span>
              ))}
              {signed && value !== null && row.missingDays > 0 && <span class="badge warn">缺 {row.missingDays} 日</span>}
              {row.through && <span class="badge warn">資料至 {row.through}</span>}
            </>
          )}
          <span class="legend-actions">
            <IconButton label={`${visible ? "隱藏" : "顯示"} ${name}`} onClick={() => extras.patchChips(kind, { visible: !visible })}>
              {visible ? <Eye {...SMALL} /> : <EyeOff {...SMALL} />}
            </IconButton>
            <IconButton label={`移除 ${name}`} onClick={() => services.removals.chips(kind, name)}>
              <X {...SMALL} />
            </IconButton>
          </span>
        </div>
      </div>
      {visible && note && pane.height >= NOTE_HEIGHT && (
        <div class="ext-note" role={state === "error" ? "alert" : "status"} style={{ top: `${pane.top}px`, height: `${pane.height}px` }}>
          {note}
          {state === "error" && (
            <button type="button" onClick={() => extras.retryChips(kind)}>
              重試
            </button>
          )}
        </div>
      )}
    </>
  );
};
