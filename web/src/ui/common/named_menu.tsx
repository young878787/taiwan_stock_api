/** 版面與自選清單共用的下拉選單＋新增／改名／刪除（刪除需再按一次確認）。 */
import { useState } from "preact/hooks";

export interface NamedMenuProps {
  /** 「版面」或「清單」，用於按鈕與欄位名稱。 */
  kind: string;
  items: readonly { id: string; name: string }[];
  selectedId: string | null;
  canRemove: boolean;
  onSelect: (id: string) => void;
  onCreate: (name: string) => void;
  onRename: (name: string) => void;
  onRemove: (id: string) => void;
}

type Mode = { kind: "idle" } | { kind: "create" | "rename"; name: string } | { kind: "remove"; id: string };

export function NamedMenu({ kind, items, selectedId, canRemove, onSelect, onCreate, onRename, onRemove }: NamedMenuProps) {
  const [mode, setMode] = useState<Mode>({ kind: "idle" });
  const selected = items.find((item) => item.id === selectedId);
  const idle = () => setMode({ kind: "idle" });

  if (mode.kind === "create" || mode.kind === "rename") {
    const submit = (event: Event) => {
      event.preventDefault();
      const name = mode.name.trim();
      if (name === "") return;
      (mode.kind === "create" ? onCreate : onRename)(name);
      idle();
    };
    return (
      <form class="named-menu" onSubmit={submit} onKeyDown={(e) => e.key === "Escape" && idle()}>
        <input
          type="text"
          aria-label={`${kind}名稱`}
          maxLength={50}
          value={mode.name}
          ref={(node) => {
            if (node && document.activeElement !== node) node.focus();
          }}
          onInput={(e) => setMode({ kind: mode.kind, name: e.currentTarget.value })}
        />
        <button type="submit">確定</button>
        <button type="button" onClick={idle}>
          取消
        </button>
      </form>
    );
  }

  if (mode.kind === "remove" && selected && mode.id === selected.id) {
    return (
      <div class="named-menu">
        <button
          type="button"
          class="danger"
          onClick={() => {
            onRemove(selected.id);
            idle();
          }}
        >
          確認刪除「{selected.name}」
        </button>
        <button type="button" onClick={idle}>
          取消
        </button>
      </div>
    );
  }

  return (
    <div class="named-menu">
      <select aria-label={kind} value={selectedId ?? ""} onChange={(e) => onSelect(e.currentTarget.value)}>
        {items.length === 0 && <option value="">尚無{kind}</option>}
        {items.map((item) => (
          <option key={item.id} value={item.id}>
            {item.name}
          </option>
        ))}
      </select>
      <button type="button" onClick={() => setMode({ kind: "create", name: `${kind} ${items.length + 1}` })}>
        新增{kind}
      </button>
      <button type="button" disabled={!selected} onClick={() => selected && setMode({ kind: "rename", name: selected.name })}>
        改名
      </button>
      <button type="button" disabled={!selected || !canRemove} onClick={() => selected && setMode({ kind: "remove", id: selected.id })}>
        刪除{kind}
      </button>
    </div>
  );
}
