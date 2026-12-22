/** 詳情卡的兩種小圖：區間位置條、近幾日買賣超長條。數值另有文字，顏色只是輔助。 */
import { directionOf, formatNumber } from "../format/quote";
import type { Flow, Range } from "./detail";

export function RangeMeter({ label, note, range, format }: { label: string; note: string; range: Range | null; format: (price: number) => string }) {
  const text = range ? `${label}（${note}）：最低 ${format(range.low)}，最高 ${format(range.high)}，收盤 ${format(range.close)}` : `${label}：無資料`;
  return (
    <div class="range-meter" title={text}>
      <div class="meter-head">
        <span>{label}</span>
        <span class="muted">{note}</span>
      </div>
      <div class="meter-row">
        <span>{range ? format(range.low) : "—"}</span>
        <div class="track" role="img" aria-label={text}>
          {range && <span class="mark" style={{ left: `${range.position * 100}%` }} />}
        </div>
        <span>{range ? format(range.high) : "—"}</span>
      </div>
    </div>
  );
}

const BAR = 7;
const STEP = 10;
const HALF = 11;

/** 以 0 為基準上下長；圓角只在資料端。 */
function barPath(x: number, height: number, up: boolean): string {
  const r = Math.min(2, height);
  const tip = up ? HALF - height : HALF + height;
  const inner = up ? tip + r : tip - r;
  return `M${x} ${HALF}V${inner}Q${x} ${tip} ${x + r} ${tip}H${x + BAR - r}Q${x + BAR} ${tip} ${x + BAR} ${inner}V${HALF}Z`;
}

const lots = (shares: number | null) => formatNumber(shares === null ? null : shares / 1000, 0, true);

export function MiniBars({ flow, slots }: { flow: Flow; slots: number }) {
  const peak = Math.max(0, ...flow.days.map((d) => Math.abs(d.value ?? 0)));
  const text = flow.days.map((d) => `${d.date.slice(5)} ${lots(d.value)} 張`);
  return (
    <svg class="mini-bars" width={slots * STEP} height={HALF * 2} role="img" aria-label={`${flow.name}近 ${flow.days.length} 日：${text.join("、") || "無資料"}`}>
      <line x1="0" x2={slots * STEP} y1={HALF} y2={HALF} />
      {flow.days.map((day, i) => {
        const x = (slots - flow.days.length + i) * STEP + (STEP - BAR) / 2;
        const height = day.value === null || peak === 0 ? 0 : (Math.abs(day.value) / peak) * (HALF - 1);
        return (
          <g key={day.date} class={directionOf(day.value)}>
            <title>{text[i]}</title>
            {height > 0 && <path d={barPath(x, Math.max(1, height), (day.value ?? 0) > 0)} />}
            {/* 滑鼠目標比長條大 */}
            <rect x={x - (STEP - BAR) / 2} y="0" width={STEP} height={HALF * 2} fill="transparent" />
          </g>
        );
      })}
    </svg>
  );
}
