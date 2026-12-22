/** 點按鈕展開的浮層；點外面或按 Esc 收合。選單項目點了就收（keepOpen 例外）。 */
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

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
      const below = from.bottom + 6;
      // 下方放不下（例如圖表下緣的控制列）就往上展開，不蓋住按鈕
      const top = align === "side" ? from.top : below + size.height > window.innerHeight - 8 ? from.top - size.height - 6 : below;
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

  return (
    <div
      class="popover"
      ref={root}
      onKeyDown={(event) => {
        if (event.key !== "Escape" || !open || event.defaultPrevented) return;
        event.stopPropagation();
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
          onClick={keepOpen ? undefined : () => setOpen(false)}
        >
          {children}
        </div>
      )}
    </div>
  );
}

export function MenuItem(props: { checked?: boolean; disabled?: boolean; onSelect: () => void; icon?: ComponentChildren; hint?: string; children: ComponentChildren }) {
  return (
    <button type="button" role="menuitemradio" class="menu-item" aria-checked={props.checked ?? false} disabled={props.disabled} onClick={props.onSelect}>
      {props.icon}
      <span>{props.children}</span>
      {props.hint && <kbd>{props.hint}</kbd>}
    </button>
  );
}
