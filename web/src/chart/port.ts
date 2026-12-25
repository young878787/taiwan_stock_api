/**
 * 圖表模組的公開介面。UI 只認識本檔的型別；繪圖函式庫（klinecharts）的型別不得出現在這裡，
 * 函式庫只在 `./kline/` 內使用，日後可整個換掉（設計文件 D5）。
 */
import type { AdjustEvent, BarColumns, ChipsResponse, DrawingItem, DrawingSet, DrawingStyle, IntradayColumns, Layout, SymbolMeta } from "../data";
import type { IndicatorParams } from "../indicators";
import type { BarChange } from "./model/change";

/** 由日 K 重採樣的週期；重播、籌碼與比較只支援這些。 */
export type DailyInterval = "1d" | "1w" | "1mo";
export type ChartInterval = "15m" | "1h" | "4h" | DailyInterval;
/** none＝原始價；forward＝前復權（最新價＝真實價）。 */
export type AdjustView = "none" | "forward";
export type ThemeName = "light" | "dark";
export type DrawingTool = DrawingItem["tool"];
/** 實心 K 棒、上漲空心 K 棒、美國線、收盤面積圖。 */
export type ChartType = "candle" | "hollow" | "ohlc" | "area";
/** percent 以畫面最左一根收盤為 0%。 */
export type PriceScale = "linear" | "log" | "percent";

/** setSeries 需要的標的資訊（SymbolMeta 的子集）。 */
export type SeriesMeta = Pick<SymbolMeta, "symbol" | "tick_rule" | "adjust_events" | "provisional_volume_date">;

/** 畫面上的一根 K 棒（已復權、已重採樣；沒有成交價的日期沒有 K 棒）。 */
export interface ChartBar {
  /**
   * 時間鍵。日 K 為交易日；週、月 K 為桶內最後交易日；分K 為 `YYYY-MM-DDTHH:MM`（台北，K 棒開始）。
   * 只要日期時用 `dayOf`（model/intraday.ts）。
   */
  date: string;
  /** 桶內第一個交易日（日 K、分K 與 date 相同）。 */
  firstDate: string;
  open: number;
  high: number;
  low: number;
  close: number;
  /** 股；缺值 = NaN。 */
  volumeShares: number;
  /** 元；缺值 = NaN。 */
  turnoverTwd: number;
  /** 量、金額仍是暫值。 */
  provisional: boolean;
  /** 分K：這根期間行情有缺漏，高低與量可能不足。 */
  incomplete?: boolean;
}

export interface ChartIndicator {
  /** `contracts/indicators.json` 的指標代號；同一代號可出現多次。 */
  id: string;
  /** 省略的參數用目錄預設值。 */
  params?: IndicatorParams;
  visible?: boolean;
  /** 輸出欄名 → 顏色（#rrggbb 或 #rrggbbaa），同版面契約的 style。 */
  style?: Record<string, string>;
  /** 預設線色的起點；省略＝清單中的位置。 */
  colorIndex?: number;
  /** 輸出欄名 → 線的粗細（1～4）與線型。 */
  line?: Record<string, { width?: number; dash?: "solid" | "dashed" | "dotted" }>;
  /** 副圖的高度與收合；主圖上的指標不使用。 */
  pane?: PaneSize;
}

export interface PaneSize {
  /** 像素，60～600。 */
  height?: number;
  collapsed?: boolean;
}

/** 籌碼副圖。 */
export type ChipsKind = ChipsResponse["kind"];
export type ChipsSeries = NonNullable<Layout["chips"]>[number]["series"];
export interface ChipsPane {
  kind: ChipsKind;
  series: ChipsSeries;
  visible?: boolean;
  pane?: PaneSize;
  /** 全期間的原始欄位（日頻、單位股）；null＝還沒載入或沒有資料。 */
  data: Extract<ChipsResponse, { kind: ChipsKind }>["columns"] | null;
}

/** 比較標的。復權與週期跟著主標的，由圖表換算。 */
export interface CompareSeries {
  symbol: string;
  color: string;
  visible?: boolean;
  bars: BarColumns;
  meta: SeriesMeta;
}

/** 圖上的一塊：主圖、第 index 個指標的副圖、籌碼副圖。 */
export type PaneKey = { kind: "main" } | { kind: "indicator"; index: number } | { kind: "chips"; chips: ChipsKind };

/** 畫面導覽的狀態。 */
export interface ViewState {
  /** 最後一根在畫面內。 */
  atLatest: boolean;
  /** 主圖價格軸是否自動縮放；函式庫無法可靠判斷時為 null。 */
  autoScale: boolean | null;
  maximized: PaneKey | null;
  /** 繪圖區右緣到容器右緣（價格軸寬）、主圖（或最大化的那一塊）下緣到容器上緣的像素；尚未掛載時省略。 */
  plot?: { right: number; bottom: number };
}

export interface DrawingOptions {
  style?: DrawingStyle;
  /** text 工具的文字（省略時為「文字」）。 */
  text?: string;
  /** fib_retracement 的比例。 */
  levels?: number[];
  /** long/short_position 的張數（1 張 = 1000 股）。 */
  qtyLots?: number;
  /** 線與通道向左、向右延伸到畫面邊緣。 */
  extendLeft?: boolean;
  extendRight?: boolean;
  /** 平行通道的中線。 */
  middleLine?: boolean;
}

/** 磁吸：弱＝靠近時吸附，強＝一律吸附到最近的開高低收。 */
export type MagnetMode = "off" | "weak" | "strong";
/** 圖層順序：移到最上、最下，或移一層。 */
export type LayerMove = "front" | "back" | "forward" | "backward";

/** 圖表上的右鍵位置。x、y 為視窗座標（給選單定位）。 */
export interface ContextTarget {
  x: number;
  y: number;
  /** 游標下的線條；沒有時為 null。 */
  drawingId: string | null;
  /** 游標處的原始價與時間鍵；不在主圖上時為 null。 */
  priceRaw: number | null;
  date: string | null;
}

/** 重播狀態；沒有在重播時整個為 null。 */
export interface ReplayState {
  /** 重播日 T：畫面只含 T（含）以前的資料。 */
  date: string;
  /** 已經走到最後一根。 */
  atEnd: boolean;
}

export interface DrawingPatch {
  style?: DrawingStyle;
  text?: string;
  locked?: boolean;
  visible?: boolean;
  levels?: number[];
  qtyLots?: number;
  extendLeft?: boolean;
  extendRight?: boolean;
  middleLine?: boolean;
}

/** 線條錨點在畫面上的現況。 */
export interface AnchorView {
  /** 儲存的交易日（不一定是畫面上那根 K 棒的日期）。 */
  time: string;
  /** 在分K 上畫的：當日時刻。 */
  clock?: string;
  priceRaw: number;
  /** 實際畫出的價格（原始價檢視＝原始價；前復權檢視＝復權後）。 */
  displayPrice: number;
  /** 對應到第幾根（可超出現有 K 棒：未來或更早的位置）。 */
  barIndex: number;
  /** 相對於圖表容器左上角的像素座標；尚未掛載時為 null。 */
  x: number | null;
  y: number | null;
}

export interface DrawingView {
  id: string;
  tool: DrawingTool;
  selected: boolean;
  anchors: AnchorView[];
}

/** K 線上的進出場標記（唯讀，不進線條存檔）。 */
export interface ChartMarker {
  /** 成交日。週、月 K 畫在所屬的那根。 */
  date: string;
  kind: "entry" | "exit";
  /** 成交價（原始價；前復權檢視時由圖表換算）。 */
  priceRaw: number;
  /** 標記旁的說明（成交價、報酬、出場原因）；放得下才顯示，否則只寫「買」「賣」。 */
  label?: string;
}

/** 標記在畫面上的現況（displayPrice 為成交價；x、y 為圖示錨點：買點在最低價、賣點在最高價）。 */
export interface MarkerView extends ChartMarker {
  barIndex: number;
  displayPrice: number;
  x: number | null;
  y: number | null;
}

export type PositionSide = "long" | "short";

/** 部位規劃的試算（價格一律原始價；不含手續費與證交稅）。 */
export interface PositionSummary {
  side: PositionSide;
  entry: number;
  target: number;
  stop: number;
  qtyLots: number;
  shares: number;
  /** 進場金額（元）。 */
  amountTwd: number;
  /** 停損時的虧損（元，正值）。 */
  riskTwd: number;
  /** 到目標時的獲利（元，正值）。 */
  rewardTwd: number;
  /** 報酬／風險；方向錯誤或停損等於進場時為 null。 */
  riskReward: number | null;
  /** 方向錯誤的說明；正確時為 null。 */
  problem: string | null;
}

export interface CrosshairInfo extends BarChange {
  bar: ChartBar;
  /** 可見指標在這根的值；暖機期為 null。vol_ma 以股為單位。 */
  indicators: {
    /** 在 setIndicators 傳入清單中的位置。 */
    index: number;
    id: string;
    params: IndicatorParams;
    values: Record<string, number | null>;
    /** 輸出欄名 → 線的顏色。 */
    colors: Record<string, string>;
  }[];
  /** 籌碼副圖在這根的全部序列；沒有籌碼副圖時省略。單位股，券資比為 %。 */
  chips?: {
    kind: ChipsKind;
    values: Partial<Record<ChipsSeries, number | null>>;
    /** 週、月 K 桶內沒有值的日數。 */
    missingDays: number;
    /** 只在最後一根、且所選序列還沒公布到最後交易日時：最後一個有值的日期。 */
    through?: string;
  }[];
  /** 比較標的在這根的漲跌幅（%，以畫面最左一根為 0）；沒有比較時省略。 */
  compare?: {
    symbol: string;
    color: string;
    changePct: number | null;
    /** 收盤（與主標的相同的復權）。 */
    close: number | null;
    /** 上市較晚：由這一天起算。 */
    since: string | null;
  }[];
}

/** 副圖的位置（圖例與按鈕要貼在各副圖左上、右上角）。不含主圖。 */
export interface PaneView {
  key: Exclude<PaneKey, { kind: "main" }>;
  /** 相對圖表容器上緣的像素。 */
  top: number;
  height: number;
}

export interface ChartPortOptions {
  theme?: ThemeName;
  /** false＝不畫函式庫內建的圖例，由外層以 HTML 呈現。 */
  builtinLegend?: boolean;
}

export interface Viewport {
  /** 可見範圍的第一根與最後一根 K 棒日期；from 可能在畫面左緣外幾根，要真正看得到的用 getRows("visible")。 */
  from: string;
  to: string;
  /** 每根 K 棒佔的像素寬。 */
  barWidth: number;
  /** 序列最後一根 K 棒中心的 x 座標（相對容器）。 */
  lastBarX: number;
}

export interface ChartError {
  code: "indicator" | "drawing" | "series" | "mount";
  message: string;
  cause?: unknown;
}

export type Unsubscribe = () => void;

export interface ChartPort {
  mount(container: HTMLElement): void;
  unmount(): void;
  resize(): void;
  setTheme(theme: ThemeName): void;

  /**
   * 設定日 K 原始價序列。同一標的再次呼叫（例如 tail 之後補上 complete）保留視窗位置；
   * 換標的時清掉線條並回到最新一根（呼叫端應先把舊標的的線條存檔）。
   */
  setSeries(bars: BarColumns, meta: SeriesMeta): void;
  /** 目前標的的 15 分K（分K 週期用）；null＝還沒有。只有最後一根變動時不整批重畫；換標的時自動清掉。 */
  setIntraday(columns: IntradayColumns | null): void;
  setInterval(interval: ChartInterval): void;
  setAdjust(adjust: AdjustView): void;
  setChartType(type: ChartType): void;
  setPriceScale(scale: PriceScale): void;
  /** 調整縮放，讓 from（含）到最後一根剛好填滿畫面。 */
  showSince(from: string): void;

  /** 平移幾根（正＝往新、負＝往舊）。 */
  scrollBars(count: number): void;
  /** 以畫面右緣那根為固定點縮放 K 棒寬。 */
  zoomBy(factor: number): void;
  scrollToLatest(animate: boolean): void;
  scrollToEarliest(): void;
  /** 該日置中、寬度不變；非交易日取其前一個交易日、超出範圍夾到頭尾。回傳實際落點。 */
  goToDate(date: string): { date: string } | null;
  /** 縮放到剛好容納該區間；以最小棒寬仍放不下時 fits 為 false（顯示迄日端）。 */
  showBetween(from: string, to: string): { fits: boolean } | null;
  /** 棒寬、位置、所有座標軸回預設；不動週期、指標、線條與副圖高度。 */
  resetView(): void;
  setAutoScale(on: true): void;
  setInvertScale(on: boolean): void;
  /** 最大化中設為 normal＝還原到最大化之前（原本收合的仍收合）。 */
  setPaneState(key: PaneKey, state: "normal" | "collapsed" | "maximized"): void;
  getViewState(): ViewState;
  onViewState(listener: () => void): Unsubscribe;
  /** 使用者拖完分隔線。 */
  onPaneResize(listener: (key: PaneKey, height: number) => void): Unsubscribe;
  /** 雙擊空白處；collapse＝同時按著 Ctrl。 */
  onPaneActivate(listener: (key: PaneKey, collapse: boolean) => void): Unsubscribe;

  setChips(items: readonly ChipsPane[]): void;
  setCompare(items: readonly CompareSeries[]): void;
  setMarks(options: { exDividend: boolean }): void;
  /** 點除權息標記；at 為視窗座標。 */
  onMarkActivate(listener: (events: readonly AdjustEvent[], at: { x: number; y: number }) => void): Unsubscribe;
  /** 畫面範圍或全部 K 棒的值（匯出、資料視窗用）；重播中只到重播日。 */
  getRows(scope: "visible" | "all"): CrosshairInfo[];

  /** 整組取代；參數不合法的指標發出 error 事件並略過。 */
  setIndicators(indicators: readonly ChartIndicator[]): void;
  /** 畫面上的 K 棒。 */
  getBars(): readonly ChartBar[];
  getViewport(): Viewport | null;
  /** 最後一根的行情與指標值；沒有 K 棒時為 null。 */
  getLatest(): CrosshairInfo | null;
  getPanes(): PaneView[];
  /** 目前畫面（含線條）的 PNG data URL，上緣加一行標題；尚未掛載時為 null。 */
  snapshot(title: string): Promise<string | null>;

  /** 進入繪圖模式：使用者點出錨點後線條成立。 */
  startDrawing(tool: DrawingTool, options?: DrawingOptions): void;
  cancelDrawing(): void;
  /** 目前的繪圖工具；沒有在繪圖時為 null。 */
  activeTool(): DrawingTool | null;
  removeDrawing(id: string): boolean;
  selectDrawing(id: string | null): void;
  selectedDrawing(): string | null;
  updateDrawing(id: string, patch: DrawingPatch): boolean;
  /** 尚未 setSeries 時為 null。 */
  getDrawings(): DrawingSet | null;
  /** 載入存檔的線條（不觸發 onDrawingsChange）；代碼與目前序列不符時發出 error。 */
  setDrawings(drawings: DrawingSet): void;
  getDrawingViews(): DrawingView[];
  /** 磁吸、連續繪圖（畫完不離開工具）、全部鎖定、全部隱藏：只影響操作與顯示，不改線條內容。 */
  setMagnet(mode: MagnetMode): void;
  setContinuousDrawing(on: boolean): void;
  setDrawingsLocked(on: boolean): void;
  setDrawingsHidden(on: boolean): void;
  /** 以既有線條的內容新增一條（貼上、再製）：換新 id 並錯開位置；回傳新 id，達上限時為 null。 */
  insertCopy(item: DrawingItem): string | null;
  reorderDrawing(id: string, move: LayerMove): void;
  /** 使用者的整組修改（改座標、拖曳圖層、全部刪除）：整組換掉，並當成一次改動發出 onDrawingsChange。 */
  replaceDrawings(items: readonly DrawingItem[]): void;
  /** 部位規劃線條的試算；不是部位工具時為 null。 */
  getPositionSummary(id: string): PositionSummary | null;

  /**
   * 重播：date 之後的價量、除權息事件、標記一律不參與任何計算（null＝離開重播）。
   * date 不是交易日時取其前最後一個交易日；超出資料範圍時夾到頭尾。
   */
  setReplay(date: string | null): void;
  getReplay(): ReplayState | null;
  /** 往後（正）或往前（負）走幾根目前週期的 K 棒；沒動時回傳 false。 */
  stepReplay(bars: number): boolean;
  /** 讓使用者在圖上點一根 K 棒（選重播起點）；回傳取消函式。 */
  pickBar(listener: (date: string) => void): Unsubscribe;

  /** 整組取代進出場標記；換標的時清掉。超出目前序列範圍的標記不畫。 */
  setMarkers(markers: readonly ChartMarker[]): void;
  /** 目前畫出來的標記。 */
  getMarkerViews(): MarkerView[];

  /** 使用者或本介面的呼叫改動線條（新增、拖動、修改、刪除）。 */
  onDrawingsChange(listener: (drawings: DrawingSet) => void): Unsubscribe;
  onSelectionChange(listener: (id: string | null) => void): Unsubscribe;
  onToolChange(listener: (tool: DrawingTool | null) => void): Unsubscribe;
  /** 雙擊線條：開啟設定或編輯文字。 */
  onDrawingActivate(listener: (id: string) => void): Unsubscribe;
  onContextMenu(listener: (target: ContextTarget) => void): Unsubscribe;
  onReplayChange(listener: (state: ReplayState | null) => void): Unsubscribe;
  /** 十字線所在的 K 棒；移出圖表時為 null。 */
  onCrosshair(listener: (info: CrosshairInfo | null) => void): Unsubscribe;
  /** 序列、指標或副圖高度改變：圖例的值與位置要重取。 */
  onLayout(listener: () => void): Unsubscribe;
  onError(listener: (error: ChartError) => void): Unsubscribe;
}
