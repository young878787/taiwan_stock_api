/** 指令面板的比對（無 DOM 依賴）：一個輸入框同時找週期、標的、指令。 */
import type { ChartInterval } from "../../chart";
import type { Layout } from "../../data";
import { INTERVALS } from "../format/labels";
import { normalize, searchSymbols, type SymbolItem } from "../state/symbol_search";

/** all＝全部；interval＝只列週期（按「,」開啟）。 */
export type PaletteMode = "all" | "interval";

export interface Command {
  id: string;
  name: string;
  keywords?: string;
  /** 顯示在右側的快捷鍵。 */
  keys?: string;
  run: () => void;
}

export type Entry =
  | { kind: "interval"; value: Layout["interval"]; name: string; keys: string }
  | { kind: "symbol"; item: SymbolItem }
  | { kind: "command"; command: Command };

export interface Section {
  title: string;
  entries: Entry[];
}

export interface Sources {
  symbols: readonly SymbolItem[];
  /** 沒有輸入時列出的標的，最新的在前。 */
  recent: readonly SymbolItem[];
  commands: readonly Command[];
  /** 沒有輸入時列出的指令。 */
  common: readonly string[];
}

const LIMIT = 8;
const WORDS: Record<ChartInterval, readonly string[]> = {
  "15m": ["15M", "15", "15分"],
  "1h": ["1H", "60", "60M", "時"],
  "4h": ["4H", "240", "240M"],
  "1d": ["1D", "D", "日"],
  "1w": ["1W", "W", "週", "周"],
  "1mo": ["1M", "M", "1MO", "月"],
};

const intervals = (match: (words: readonly string[]) => boolean): Entry[] =>
  INTERVALS.filter(([value]) => match(WORDS[value])).map(([value, name]) => ({
    kind: "interval",
    value,
    name: `切換到${name} K`,
    keys: WORDS[value][0] as string,
  }));

/** 名稱開頭＞名稱包含＞關鍵字包含；同級維持原順序。 */
function findCommands(commands: readonly Command[], query: string): Command[] {
  const rank = ({ name, keywords = "" }: Command): number => {
    const at = normalize(name).indexOf(query);
    return at === 0 ? 0 : at > 0 ? 1 : normalize(keywords).includes(query) ? 2 : 3;
  };
  return commands
    .map((command) => ({ command, level: rank(command) }))
    .filter(({ level }) => level < 3)
    .sort((a, b) => a.level - b.level)
    .map(({ command }) => command);
}

const symbolEntries = (items: readonly SymbolItem[]): Entry[] => items.slice(0, LIMIT).map((item) => ({ kind: "symbol", item }));
const commandEntries = (commands: readonly Command[]): Entry[] => commands.slice(0, LIMIT).map((command) => ({ kind: "command", command }));

export function findEntries(text: string, mode: PaletteMode, { symbols, recent, commands, common }: Sources): Section[] {
  const query = normalize(text);
  const sections: Section[] =
    mode === "interval"
      ? [{ title: "週期", entries: intervals((words) => words.some((word) => word.startsWith(query))) }]
      : query === ""
        ? [
            { title: "最近看過", entries: symbolEntries(recent) },
            { title: "指令", entries: commandEntries(common.flatMap((id) => commands.find((command) => command.id === id) ?? [])) },
          ]
        : [
            { title: "週期", entries: intervals((words) => words.includes(query)) },
            { title: "標的", entries: symbolEntries(searchSymbols(symbols, query, LIMIT)) },
            { title: "指令", entries: commandEntries(findCommands(commands, query)) },
          ];
  return sections.filter(({ entries }) => entries.length > 0);
}
