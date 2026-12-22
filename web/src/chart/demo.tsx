/**
 * 圖表示範頁（`chart-demo.html`）：E2E 與手動檢查用，不在正式建置內。
 * 資料一律經 data 層；`window.__demo` 供 E2E 讀取圖表狀態。
 */
import { render } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import { createApiClient, createBarsLoader, createIdbCache, type BarColumns, type SymbolMeta } from "../data";
import { catalog } from "../indicators";
import {
  bindDrawingStore,
  createChartPort,
  createDrawingStore,
  type AdjustView,
  type ChartError,
  type ChartIndicator,
  type ChartInterval,
  type ChartPort,
  type ContextTarget,
  type CrosshairInfo,
  type DrawingStore,
  type DrawingStoreEvent,
  type DrawingTool,
  type MagnetMode,
  type PriceScale,
  type ThemeName,
} from "./index";

/** 按鈕只放常用的，其餘在下拉選單：示範頁的圖表高度固定，E2E 的座標才不會跟著變。 */
const MORE_TOOLS: [DrawingTool, string][] = [
  ["horizontal_ray", "水平射線"],
  ["vertical_line", "垂直線"],
  ["cross_line", "十字線"],
  ["arrow", "箭頭"],
  ["polyline", "折線"],
  ["triangle", "三角形"],
  ["ellipse", "橢圓"],
  ["brush", "畫筆"],
  ["highlighter", "螢光筆"],
  ["fib_extension", "費波那契延伸"],
  ["fib_channel", "費波那契通道"],
  ["callout", "標註"],
  ["price_label", "價格標籤"],
  ["measure", "量尺"],
  ["limit_price", "漲跌停價"],
];
const TOOLS: [DrawingTool, string][] = [
  ["trend_line", "趨勢線"],
  ["horizontal_line", "水平線"],
  ["ray", "射線"],
  ["parallel_channel", "平行通道"],
  ["fib_retracement", "費波那契"],
  ["rectangle", "矩形"],
  ["text", "文字"],
  ["long_position", "多單規劃"],
  ["short_position", "空單規劃"],
];

interface DemoState {
  port: ChartPort;
  store: DrawingStore;
  /** 目前載入到哪個階段。 */
  loaded: { symbol: string; stage: "tail" | "complete" } | null;
  errors: ChartError[];
  saves: DrawingStoreEvent[];
  crosshair: CrosshairInfo | null;
  /** 雙擊的線條與右鍵選單的內容，依發生順序。 */
  activated: string[];
  menus: ContextTarget[];
}

declare global {
  interface Window {
    __demo: DemoState;
  }
}

const params = new URLSearchParams(location.search);
const api = createApiClient();
const loader = createBarsLoader({ api, cache: createIdbCache() });
const port = createChartPort({ theme: (params.get("theme") as ThemeName | null) ?? "light" });
const store = createDrawingStore({ api, debounceMs: 200 });
const binding = bindDrawingStore(port, store);
const demo: DemoState = { port, store, loaded: null, errors: [], saves: [], crosshair: null, activated: [], menus: [] };
window.__demo = demo;
window.addEventListener("pagehide", () => void store.flush());

async function open(symbol: string, onError: (message: string) => void): Promise<void> {
  let opened = false;
  const show = (stage: "tail" | "complete", bars: BarColumns, meta: SymbolMeta) => {
    port.setSeries(bars, meta);
    demo.loaded = { symbol, stage };
    if (!opened) void binding.open(symbol);
    opened = true;
  };
  try {
    await loader.load(symbol, (event) => {
      if (event.type !== "meta") show(event.type, event.bars, event.meta);
    });
  } catch (error) {
    onError(String(error));
  }
}

function App() {
  const container = useRef<HTMLDivElement>(null);
  const [symbol, setSymbol] = useState(params.get("symbol") ?? "2330");
  const [interval, setInterval] = useState<ChartInterval>("1d");
  const [adjust, setAdjust] = useState<AdjustView>("none");
  const [shown, setShown] = useState<string[]>(["sma", "vol_ma"]);
  const [tool, setTool] = useState<DrawingTool | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [text, setText] = useState("備註");
  const [status, setStatus] = useState("");

  useEffect(() => {
    port.mount(container.current as HTMLDivElement);
    const off = [
      port.onToolChange(setTool),
      port.onSelectionChange(setSelected),
      port.onError((error) => {
        demo.errors.push(error);
        setStatus(error.message);
      }),
      port.onDrawingActivate((id) => demo.activated.push(id)),
      port.onContextMenu((target) => demo.menus.push(target)),
      port.onCrosshair((info) => (demo.crosshair = info)),
      store.subscribe((event) => {
        demo.saves.push(event);
        if (event.type === "error") setStatus(`線條${event.op === "load" ? "讀取" : "儲存"}失敗`);
        else if (event.type === "status" && event.status.kind === "saved") setStatus("線條已儲存");
      }),
    ];
    return () => {
      off.forEach((unsubscribe) => unsubscribe());
      port.unmount();
    };
  }, []);

  useEffect(() => void open(symbol, setStatus), [symbol]);
  useEffect(() => port.setIndicators(shown.map((id): ChartIndicator => ({ id }))), [shown]);

  const summary = selected ? port.getPositionSummary(selected) : null;

  // 同步套用（不經 useEffect），E2E 選完選項即可讀到結果
  const changeInterval = (next: ChartInterval) => {
    port.setInterval(next);
    setInterval(next);
  };
  const changeAdjust = (next: AdjustView) => {
    port.setAdjust(next);
    setAdjust(next);
  };

  const start = (name: DrawingTool) => port.startDrawing(name, name === "text" || name === "callout" ? { text } : {});

  return (
    <div class="demo">
      <div class="bar">
        <input type="text" aria-label="代碼" value={symbol} onChange={(e) => setSymbol(e.currentTarget.value.trim())} />
        <select aria-label="週期" value={interval} onChange={(e) => changeInterval(e.currentTarget.value as ChartInterval)}>
          <option value="1d">日</option>
          <option value="1w">週</option>
          <option value="1mo">月</option>
        </select>
        <select aria-label="復權" value={adjust} onChange={(e) => changeAdjust(e.currentTarget.value as AdjustView)}>
          <option value="none">原始價</option>
          <option value="forward">前復權</option>
        </select>
        <select aria-label="座標軸" onChange={(e) => port.setPriceScale(e.currentTarget.value as PriceScale)}>
          <option value="linear">線性</option>
          <option value="log">對數</option>
          <option value="percent">百分比</option>
        </select>
        <select aria-label="磁吸" onChange={(e) => port.setMagnet(e.currentTarget.value as MagnetMode)}>
          <option value="off">不吸附</option>
          <option value="weak">弱磁吸</option>
          <option value="strong">強磁吸</option>
        </select>
        <select
          aria-label="其他工具"
          value={MORE_TOOLS.some(([name]) => name === tool) ? (tool as string) : ""}
          onChange={(e) => e.currentTarget.value && start(e.currentTarget.value as DrawingTool)}
        >
          <option value="">其他工具</option>
          {MORE_TOOLS.map(([name, label]) => (
            <option key={name} value={name}>
              {label}
            </option>
          ))}
        </select>
        {TOOLS.map(([name, label]) => (
          <button
            key={name}
            aria-pressed={tool === name}
            onClick={() => (tool === name ? port.cancelDrawing() : start(name))}
          >
            {label}
          </button>
        ))}
        <input type="text" aria-label="文字內容" value={text} onInput={(e) => setText(e.currentTarget.value)} />
        <button disabled={!selected} onClick={() => selected && port.removeDrawing(selected)}>
          刪除
        </button>
        {catalog.indicators.map((spec) => (
          <label key={spec.id}>
            <input
              type="checkbox"
              checked={shown.includes(spec.id)}
              onChange={() => setShown(shown.includes(spec.id) ? shown.filter((id) => id !== spec.id) : [...shown, spec.id])}
            />
            {spec.id}
          </label>
        ))}
      </div>
      <div class="status">
        {status}
        {summary && ` ｜風報比 ${summary.riskReward?.toFixed(2) ?? summary.problem}（未含成本）`}
      </div>
      <div class="chart" ref={container} />
    </div>
  );
}

const root = document.getElementById("app");
if (root) render(<App />, root);
