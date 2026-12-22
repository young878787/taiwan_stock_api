/**
 * 觀察清單的編輯（純函式）。`symbols` 是成員與順序的唯一依據，`sections` 只分組；
 * 每個操作都回傳「套在最新版本上」的函式，沒有實際變化時回傳同一份（見 doc_store）。
 */
import type { Watchlist } from "../../data";
import type { Collection } from "../state/collection";
import { MAX_SYMBOLS, newWatchlist } from "../state/defaults";

export interface Group {
  /** null＝未分組，固定排最前面。 */
  id: string | null;
  name: string;
  collapsed: boolean;
  symbols: string[];
}

type Edit = (list: Watchlist) => Watchlist;

/** 落點：放在同組的 before 之前；before 為 null 時排在組尾。 */
export interface Place {
  section: string | null;
  before: string | null;
}

/** 依契約解讀：列了但不在 symbols 裡的代碼忽略，重複者以第一組為準，組內順序依 symbols。 */
export function groupsOf(list: Watchlist): Group[] {
  const sections = list.sections ?? [];
  const owner = new Map<string, string>();
  for (const { id, symbols } of sections) for (const code of symbols) if (!owner.has(code)) owner.set(code, id);
  const members = (id: string | null) => list.symbols.filter((code) => (owner.get(code) ?? null) === id);
  return [
    { id: null, name: "", collapsed: false, symbols: members(null) },
    ...sections.map(({ id, name, collapsed }) => ({ id, name, collapsed: collapsed ?? false, symbols: members(id) })),
  ];
}

/** 寫回時 symbols 依畫面順序排列，只認得 symbols 的舊版也看到一樣的順序。 */
function write(list: Watchlist, groups: readonly Group[]): Watchlist {
  const sections = groups.flatMap(({ id, name, collapsed, symbols }) =>
    id === null ? [] : [{ id, name, ...(collapsed && { collapsed }), symbols }],
  );
  const next: Watchlist = { ...list, symbols: groups.flatMap((g) => g.symbols) };
  if (sections.length > 0) next.sections = sections;
  else delete next.sections;
  return next;
}

/** 新增或移動一檔；清單已滿時不加。 */
export const place =
  (symbol: string, { section, before }: Place): Edit =>
  (list) => {
    if (symbol === before) return list;
    const known = list.symbols.includes(symbol);
    if (!known && list.symbols.length >= MAX_SYMBOLS) return list;
    const groups = groupsOf(list).map((g) => ({ ...g, symbols: g.symbols.filter((code) => code !== symbol) }));
    // 分組可能剛在別處刪掉：退回未分組
    const target = groups.find((g) => g.id === section) ?? (groups[0] as Group);
    const at = before === null ? -1 : target.symbols.indexOf(before);
    target.symbols.splice(at < 0 ? target.symbols.length : at, 0, symbol);
    const next = write(list, groups);
    return known && JSON.stringify(groupsOf(next)) === JSON.stringify(groupsOf(list)) ? list : next;
  };

export const add = (symbol: string): Edit => (list) => (list.symbols.includes(symbol) ? list : place(symbol, { section: null, before: null })(list));

export const remove =
  (symbol: string): Edit =>
  (list) =>
    list.symbols.includes(symbol) ? write(list, groupsOf(list).map((g) => ({ ...g, symbols: g.symbols.filter((code) => code !== symbol) }))) : list;

/** 鍵盤上移（-1）／下移（+1）一格；到組的邊緣就跨到相鄰分組。 */
export const nudge =
  (symbol: string, delta: -1 | 1): Edit =>
  (list) => {
    const groups = groupsOf(list);
    const g = groups.findIndex(({ symbols }) => symbols.includes(symbol));
    const group = groups[g];
    if (!group) return list;
    const i = group.symbols.indexOf(symbol);
    if (delta < 0 && i > 0) return place(symbol, { section: group.id, before: group.symbols[i - 1] as string })(list);
    if (delta > 0 && i < group.symbols.length - 1) return place(symbol, { section: group.id, before: group.symbols[i + 2] ?? null })(list);
    const next = groups[g + delta];
    return next ? place(symbol, { section: next.id, before: delta > 0 ? (next.symbols[0] ?? null) : null })(list) : list;
  };

export const addSection =
  (name: string, id: string): Edit =>
  (list) =>
    (list.sections?.length ?? 0) >= 50 ? list : write(list, [...groupsOf(list), { id, name, collapsed: false, symbols: [] }]);

const editSection =
  (id: string, change: Partial<Pick<Group, "name" | "collapsed">>): Edit =>
  (list) =>
    list.sections?.some((s) => s.id === id) ? write(list, groupsOf(list).map((g) => (g.id === id ? { ...g, ...change } : g))) : list;

export const renameSection = (id: string, name: string) => editSection(id, { name });
export const collapseSection = (id: string, collapsed: boolean) => editSection(id, { collapsed });

/** 只拿掉分組，成員回到未分組。 */
export const removeSection =
  (id: string): Edit =>
  (list) => {
    const groups = groupsOf(list);
    const gone = groups.find((g) => g.id === id);
    if (!gone) return list;
    const rest = groups.filter((g) => g !== gone);
    return write(list, rest.map((g) => (g.id === null ? { ...g, symbols: [...g.symbols, ...gone.symbols] } : g)));
  };

export const moveSection =
  (id: string, delta: -1 | 1): Edit =>
  (list) => {
    const [ungrouped, ...sections] = groupsOf(list) as [Group, ...Group[]];
    const from = sections.findIndex((g) => g.id === id);
    const other = sections[from + delta];
    if (from < 0 || !other) return list;
    sections[from + delta] = sections[from] as Group;
    sections[from] = other;
    return write(list, [ungrouped, ...sections]);
  };

export function copyOf(list: Watchlist, name: string, newId: () => string): Watchlist {
  const copy = write({ ...newWatchlist(name), symbols: [] }, groupsOf(list));
  return copy.sections ? { ...copy, sections: copy.sections.map((s) => ({ ...s, id: newId() })) } : copy;
}

/** 加進目前的清單；一份清單都沒有時先建立。 */
export function addToWatchlist(watchlists: Pick<Collection<Watchlist>, "current" | "update" | "create">, symbol: string): void {
  if (watchlists.current.peek()) watchlists.update(add(symbol));
  else watchlists.create(newWatchlist("自選", [symbol]));
}
