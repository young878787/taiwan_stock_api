/** 指令面板的指令清單：每一項只呼叫既有的服務方法。 */
import type { ChipsKind } from "../../chart";
import { keyText } from "../drawing/shortcuts";
import { ADJUSTS, CHIPS_NAMES } from "../format/labels";
import { BUILTIN_TEMPLATES, readTemplates } from "../indicators/templates";
import type { Services } from "../services";
import { copyImageProblem } from "../shell/clipboard";
import { CHART_TYPES, toggleFullscreen } from "../topbar/actions";
import type { Command } from "./parse";

/** 沒有輸入時列出的指令。 */
export const COMMON = ["indicators", "template:均線組", "compare", "goto", "reset", "csv:visible", "replay", "help"] as const;

const CHIPS = ["institutional", "margin"] as const;
const CHIPS_WORDS: Record<ChipsKind, string> = { institutional: "籌碼 外資 投信 自營商 買賣超", margin: "籌碼 融資 融券 券資比 信用" };

interface Options {
  openIndicators: () => void;
  /** 手機沒有鍵盤：不列快捷鍵說明。 */
  narrow: boolean;
}

export function commandsOf(services: Services, { openIndicators, narrow }: Options): Command[] {
  const { chart, exporter, dialog, drawing, patchLayout } = services;
  const { replay } = chart;
  const layout = services.layouts.current.peek();
  const chips = layout?.chips ?? [];
  const symbol = chart.requested.peek();
  const watched = services.watchlists.current.peek()?.symbols.includes(symbol) ?? false;
  const comparing = (layout?.compare?.length ?? 0) > 0;
  const inverted = layout?.invert_scale ?? false;
  const replaying = replay.picking.peek() || replay.date.peek() !== null;
  const goPage = (hash: string) => () => (location.hash = hash);

  return [
    { id: "indicators", name: "新增指標", keywords: "技術指標 indicator", keys: "/", run: openIndicators },
    ...[...BUILTIN_TEMPLATES, ...readTemplates()].map(({ name, indicators }) => ({
      id: `template:${name}`,
      name: `套用「${name}」`,
      keywords: "指標樣版 template",
      run: () => services.removals.template(name, indicators),
    })),
    ...CHIPS.map((kind) => {
      const added = chips.some((item) => item.kind === kind);
      return {
        id: `chips:${kind}`,
        name: `${added ? "移除" : "加入"}${CHIPS_NAMES[kind]}副圖`,
        keywords: CHIPS_WORDS[kind],
        run: () => (added ? services.removals.chips(kind, CHIPS_NAMES[kind]) : services.extras.toggleChips(kind)),
      };
    }),
    {
      id: "watch",
      name: watched ? `把 ${symbol} 移出自選` : `把 ${symbol} 加入自選`,
      keywords: "自選 觀察清單 watchlist",
      run: () => services.toggleWatched(symbol),
    },
    { id: "compare", name: "比較標的", keywords: "疊圖 相對強弱 compare", run: () => (dialog.value = { kind: "compare" }) },
    { id: "goto", name: "跳到日期", keywords: "區間 go to date", keys: keyText("Alt+G"), run: () => (dialog.value = { kind: "goto" }) },
    { id: "reset", name: "重設圖表", keywords: "縮放 還原 reset", keys: keyText("Alt+R"), run: () => chart.port.peek()?.resetView() },
    // 比較時只有百分比座標可比
    ...(comparing
      ? []
      : [
          { id: "scale:linear", name: "線性座標", keywords: "價格座標 linear", run: () => patchLayout({ price_scale: "linear" }) },
          { id: "scale:log", name: "對數座標", keywords: "價格座標 log", keys: keyText("Alt+L"), run: () => patchLayout({ price_scale: "log" }) },
        ]),
    { id: "scale:percent", name: "百分比座標", keywords: "價格座標 % percent", keys: keyText("Alt+P"), run: () => patchLayout({ price_scale: "percent" }) },
    {
      id: "scale:invert",
      name: inverted ? "取消反轉座標" : "反轉座標",
      keywords: "價格座標 上下顛倒 invert",
      keys: keyText("Alt+I"),
      run: () => patchLayout({ invert_scale: !inverted }),
    },
    ...ADJUSTS.map(([adjust, name]) => ({
      id: `adjust:${adjust}`,
      name: `顯示${name}`,
      keywords: "復權 還原權值 除權息",
      run: () => patchLayout({ adjust }),
    })),
    ...CHART_TYPES.map(([type, name]) => ({ id: `type:${type}`, name, keywords: "圖型 chart type", run: () => patchLayout({ chart_type: type }) })),
    { id: "image:save", name: "下載圖片", keywords: "截圖 匯出 png snapshot", keys: keyText("Alt+S"), run: () => void exporter.saveImage() },
    ...(copyImageProblem() === null ? [{ id: "image:copy", name: "複製圖片", keywords: "截圖 匯出 剪貼簿", run: () => void exporter.copyImage() }] : []),
    { id: "csv:visible", name: "下載 CSV（畫面範圍）", keywords: "匯出 excel export", run: () => exporter.saveCsv("visible") },
    { id: "csv:all", name: "下載 CSV（全部）", keywords: "匯出 excel export", run: () => exporter.saveCsv("all") },
    {
      id: "replay",
      name: replaying ? "離開重播" : "K 棒重播",
      keywords: "replay",
      run: () => (replaying ? replay.leave() : replay.pick()),
    },
    { id: "theme", name: services.theme.peek() === "dark" ? "切換成淺色主題" : "切換成深色主題", keywords: "深淺色 theme", run: services.toggleTheme },
    { id: "fullscreen", name: "全螢幕", keywords: "fullscreen", run: () => void toggleFullscreen() },
    { id: "page:chart", name: "看盤頁", keywords: "圖表 chart", run: goPage("#/") },
    { id: "page:backtest", name: "回測頁", keywords: "backtest", run: goPage("#/backtest") },
    { id: "page:research", name: "量化研究頁", keywords: "研究報告 因子 qlab research", run: goPage("#/research") },
    { id: "page:system", name: "系統頁", keywords: "狀態 日誌 system", run: goPage("#/system") },
    ...(narrow ? [] : [{ id: "help", name: "快捷鍵說明", keywords: "鍵盤 說明 help", keys: "?", run: () => (drawing.help.value = true) }]),
  ];
}
