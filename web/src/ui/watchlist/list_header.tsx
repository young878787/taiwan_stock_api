/** 清單標題列：切換清單、加入標的，其餘操作收進「⋯」選單。 */
import { ChevronDown, Copy, FolderPlus, ListPlus, MoreHorizontal, Pencil, Trash2 } from "lucide-preact";
import { useState } from "preact/hooks";

import { uuid } from "../../chart/model/drawing/drawings";
import { ICON } from "../common/icon_button";
import { MenuItem, Popover } from "../common/popover";
import type { Services } from "../services";
import { newWatchlist } from "../state/defaults";
import { AddSymbol } from "./add_symbol";
import { addSection, copyOf } from "./edit";
import { NameForm } from "./name_form";

type Mode = "idle" | "create" | "rename" | "section" | "remove";
const MENU = { ...ICON, size: 16 };

export function ListHeader({ services }: { services: Services }) {
  const { watchlists, watchPrefs } = services;
  const [mode, setMode] = useState<Mode>("idle");
  const items = watchlists.items.value;
  const list = watchlists.current.value;
  const idle = () => setMode("idle");

  if (mode === "create") {
    return (
      <NameForm label="清單名稱" initial={`清單 ${items.length + 1}`} onSubmit={(name) => watchlists.create(newWatchlist(name))} onClose={idle} />
    );
  }
  if (list && mode === "rename") {
    const rename = (name: string) => watchlists.update((doc) => (doc.name === name ? doc : { ...doc, name }));
    return <NameForm label="清單名稱" initial={list.name} onSubmit={rename} onClose={idle} />;
  }
  if (list && mode === "section") {
    return <NameForm label="分組名稱" initial="新分組" onSubmit={(name) => watchlists.update(addSection(name, uuid()))} onClose={idle} />;
  }
  if (list && mode === "remove") {
    return (
      <div class="name-form">
        <button
          type="button"
          class="danger"
          onClick={() => {
            void watchlists.remove(list.id);
            idle();
          }}
        >
          確認刪除「{list.name}」
        </button>
        <button type="button" onClick={idle}>
          取消
        </button>
      </div>
    );
  }

  const { volume } = watchPrefs.value.value;
  return (
    <header class="watch-head">
      <Popover
        label="切換清單"
        triggerClass="text-button list-name"
        disabled={items.length === 0}
        trigger={
          <>
            <span>{list?.name ?? "自選"}</span>
            <ChevronDown {...ICON} size={14} />
          </>
        }
      >
        {items.map((item) => (
          <MenuItem key={item.id} checked={item.id === list?.id} hint={String(item.symbols.length)} onSelect={() => watchlists.select(item.id)}>
            {item.name}
          </MenuItem>
        ))}
      </Popover>
      <span class="spacer" />
      <AddSymbol services={services} />
      <Popover label="清單選單" align="end" trigger={<MoreHorizontal {...ICON} />}>
        <MenuItem icon={<ListPlus {...MENU} />} onSelect={() => setMode("create")}>
          新增清單
        </MenuItem>
        <MenuItem icon={<Pencil {...MENU} />} disabled={!list} onSelect={() => setMode("rename")}>
          改名
        </MenuItem>
        <MenuItem
          icon={<Copy {...MENU} />}
          disabled={!list}
          onSelect={() => list && watchlists.create(copyOf(list, `${list.name} 複本`.slice(0, 50), uuid))}
        >
          複製清單
        </MenuItem>
        <MenuItem icon={<FolderPlus {...MENU} />} disabled={!list} onSelect={() => setMode("section")}>
          新增分組
        </MenuItem>
        <MenuItem checked={volume} onSelect={() => watchPrefs.set({ volume: !volume })}>
          顯示成交量
        </MenuItem>
        <MenuItem icon={<Trash2 {...MENU} />} disabled={!list} onSelect={() => setMode("remove")}>
          刪除清單
        </MenuItem>
      </Popover>
    </header>
  );
}
