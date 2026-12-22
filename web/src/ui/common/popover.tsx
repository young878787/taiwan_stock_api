/** 點按鈕展開的浮層；點外面或按 Esc 收合。選單項目點了就收（keepOpen 例外）。 */
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import { focusMenu, onMenuKeyDown } from "./menu_keys";

interface Props {
  label: string;
  hint?: string;
  trigger: ComponentChildren;
  triggerClass?: string;
  disabled?: boolean;
  /** 對齊按鈕的哪一側；side＝往右展開（左側工具列用）。 */
  align?: "start" | "end" | "side";
  /** 內容是表單時，點內容不收合。 */
  keepOpen?: boolean;
  children: ComponentChildren;
}

export function Popover({ label, hint, trigger, triggerClass = "icon-button", disabled, align = "start", keepOpen, children }: Props) {
  const [open, setOpen] = useState(false);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const [at, setAt] = useState<{ left: number; top: number } | null>(null);

  useEffect(() => {
    if (!open) return setAt(null);
    const from = button.current?.getBoundingClientRect();
    const size = content.current?.getBoundingClientRect();
    if (from && size) {
      // 固定定位：外層工具列會捲動、裁切，不能用相對定位
      const left = align === "side" ? from.right + 6 : align === "end" ? from.right - size.width : from.left;
      const above = from.top - size.height - 6;
      // 下方放不下就往上開
      const below = from.bottom + 6 + size.height <= window.innerHeight - 8 || above < 8 ? from.bottom + 6 : above;
      const top = align === "side" ? from.top : below;
      setAt({
        left: Math.max(8, Math.min(left, window.innerWidth - size.width - 8)),
        top: Math.max(8, Math.min(top, window.innerHeight - size.height - 8)),
      });
    }
    const onPointer = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onPointer, true);
    return () => document.removeEventListener("pointerdown", onPointer, true);
  }, [open, align]);

  // 定位後才看得到，看得到才能取得焦點
  useEffect(() => {
    if (at && !keepOpen && content.current) focusMenu(content.current);
  }, [at, keepOpen]);

  return (
    <div
      class="popover"
      ref={root}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !open || event.defaultPrevented) return;
        event.stopPropagation();
        // 在對話框裡時，這次 Esc 只收浮層、不關對話框
        event.preventDefault();
        setOpen(false);
        button.current?.focus();
      }}
    >
      <button
        ref={button}
        type="button"
        class={triggerClass}
        aria-label={label}
        title={hint ?? label}
        aria-haspopup="true"
        aria-expanded={open}
        disabled={disabled}
        onClick={() => setOpen(!open)}
      >
        {trigger}
      </button>
      {open && (
        <div
          ref={content}
          class="popover-content"
          role={keepOpen ? "group" : "menu"}
          aria-label={label}
          style={at ? { left: `${at.left}px`, top: `${at.top}px` } : { visibility: "hidden" }}
          onKeyDown={keepOpen ? undefined : (event) => onMenuKeyDown(event, event.currentTarget)}
          onClick={
            keepOpen
              ? undefined
              : (event) => {
                  setOpen(false);
                  // 用鍵盤選的把焦點還給按鈕；用滑鼠選的留給圖表快捷鍵
                  if (event.detail === 0) button.current?.focus();
                }
          }
        >
          {children}
        </div>
      )}
    </div>
  );
}

interface MenuItemProps {
  /** 有給才是單選項目，沒給是一般動作。 */
  checked?: boolean;
  disabled?: boolean;
  danger?: boolean;
  onSelect: () => void;
  icon?: ComponentChildren;
  hint?: string;
  /** 滑鼠提示，例如停用的原因。 */
  title?: string | undefined;
  children: ComponentChildren;
}

export function MenuItem({ checked, disabled, danger, onSelect, icon, hint, title, children }: MenuItemProps) {
  const role = checked === undefined ? { role: "menuitem" as const } : { role: "menuitemradio" as const, "aria-checked": checked };
  return (
    <button type="button" {...role} class={danger ? "menu-item danger" : "menu-item"} disabled={disabled} title={title} onClick={onSelect}>
      {icon}
      <span>{children}</span>
      {hint && <kbd aria-hidden="true">{hint}</kbd>}
    </button>
  );
}
