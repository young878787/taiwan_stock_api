/**
 * 除權息標記：畫在主圖下緣的畫布上（截圖因此也有），上面疊透明按鈕負責點擊與鍵盤焦點。
 * 按鈕的位置在畫布重畫時一起更新，拖曳中不會分離。
 */
import { registerIndicator, type Chart, type IndicatorDrawParams } from "klinecharts";

import type { AdjustEvent } from "../../../data";
import { crowded, eventName, placeEvents, type EventMark } from "../../model/extras/events";
import { CANDLE, type ChartHost } from "../host";
import { FONT_FAMILY, PALETTES } from "../theme";

export type MarkListener = (events: readonly AdjustEvent[], at: { x: number; y: number }) => void;

type Draw = (params: IndicatorDrawParams<unknown, unknown, Extend>) => void;
interface Extend {
  draw: Draw;
}

const NAME = "ks_marks";
const SIZE = 16;
/** 標記中心距主圖下緣。 */
const BOTTOM = 11;
/** 有標記時量柱往上讓出的像素。 */
const VOLUME_LIFT = 22;
/** 超過這個距離是拖曳圖表，不是點標記。 */
const CLICK_SLOP = 4;

let registered = false;
function register(): void {
  if (registered) return;
  registered = true;
  registerIndicator<unknown, unknown, Extend>({
    name: NAME,
    // 蓋在指標線之上
    zLevel: 10,
    calc: () => [],
    draw: (params) => {
      params.indicator.extendData.draw(params);
      return true;
    },
  });
}

export function createEventLayer(chart: Chart, host: ChartHost, activate: MarkListener) {
  register();
  let shown = false;
  let marks: { mark: EventMark; button: HTMLButtonElement }[] = [];
  let signature = "";

  const paint: Draw = ({ ctx, bounding, xAxis }) => {
    const palette = PALETTES[host.theme()];
    const y = bounding.height - BOTTOM;
    const xs = marks.map(({ mark }) => xAxis.convertToPixel(mark.index));
    const compact = crowded(xs);
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.setLineDash([]); // 函式庫畫完最新價的虛線不會還原
    ctx.font = `10px ${FONT_FAMILY}`;
    marks.forEach(({ mark, button }, i) => {
      const x = xs[i] as number;
      button.hidden = x < 0 || x > bounding.width;
      if (button.hidden) return;
      const width = compact[i] ? 8 : Math.max(SIZE, mark.text.length * 10 + 8);
      const height = compact[i] ? 8 : SIZE;
      button.classList.toggle("compact", compact[i] ?? false);
      button.style.width = `${width}px`;
      button.style.height = `${height}px`;
      button.style.transform = `translate(${x - width / 2}px, ${y - height / 2}px)`;
      ctx.beginPath();
      ctx.roundRect(x - width / 2, y - height / 2, width, height, height / 2);
      ctx.fillStyle = compact[i] ? palette.drawing : palette.background;
      ctx.fill();
      if (compact[i]) return;
      ctx.strokeStyle = palette.drawing;
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.fillStyle = palette.drawing;
      ctx.fillText(mark.text, x, y + 0.5);
    });
  };

  /** 量柱貼著主圖下緣：有標記時往上讓，免得被壓住。 */
  const liftVolume = () => {
    const bottom = marks.length > 0 ? VOLUME_LIFT : 0;
    for (const axis of chart.getYAxes({ paneId: CANDLE }).slice(1)) {
      if (axis.gap.bottom !== bottom) chart.overrideYAxis({ paneId: CANDLE, id: axis.id, gap: { bottom } });
    }
  };

  const buttonOf = ({ events }: EventMark): HTMLButtonElement => {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "ext-mark";
    button.ariaLabel = events.map((event) => `${event.ex_date} ${eventName(event)}`).join("、");
    button.title = button.ariaLabel;
    // 第一次重畫後才知道位置
    button.hidden = true;
    let from: { x: number; y: number } | null = null;
    button.addEventListener("pointerdown", ({ clientX, clientY }) => (from = { x: clientX, y: clientY }));
    // 函式庫在 touchend 取消預設行為，click 會跟著不見
    button.addEventListener("touchstart", (event) => event.stopPropagation(), { passive: true });
    button.addEventListener("click", ({ detail, clientX, clientY }) => {
      const dragged = detail > 0 && from !== null && Math.hypot(clientX - from.x, clientY - from.y) > CLICK_SLOP;
      from = null;
      if (dragged) return;
      const rect = button.getBoundingClientRect();
      activate(events, { x: rect.left + rect.width / 2, y: rect.top });
    });
    return button;
  };

  const clear = () => {
    marks.forEach(({ button }) => button.remove());
    marks = [];
  };

  const update = () => {
    const next = shown ? placeEvents(host.events(), host.bars()) : [];
    const key = JSON.stringify(next);
    if (key !== signature) {
      signature = key;
      clear();
      const main = chart.getDom(CANDLE, "main");
      marks = next.map((mark) => ({ mark, button: buttonOf(mark) }));
      main?.append(...marks.map(({ button }) => button));
      if (marks.length === 0) chart.removeIndicator({ id: NAME });
      else if (chart.getIndicators({ id: NAME }).length === 0) {
        chart.createIndicator({ name: NAME, id: NAME, paneId: CANDLE, extendData: { draw: (params: Parameters<Draw>[0]) => paint(params) } }, true);
      } else chart.overrideIndicator({ name: NAME, id: NAME, calcParams: [key] });
    }
    liftVolume();
  };

  return {
    update,
    liftVolume,
    set(on: boolean): void {
      shown = on;
      update();
    },
    dispose: clear,
  };
}
