/**
 * 共用對話框：原生 <dialog>，焦點不外流、Esc 關閉、關閉後焦點回到原處都由瀏覽器負責。
 * 掛上就開啟，卸下就關閉；開關由外層的狀態決定。
 */
import { X } from "lucide-preact";
import type { ComponentChildren } from "preact";
import { useEffect, useId, useRef } from "preact/hooks";

import { useDrag } from "./drag";
import { ICON, IconButton } from "./icon_button";

interface DialogProps {
  title: string;
  onClose: () => void;
  children: ComponentChildren;
  /** 底部按鈕列。 */
  footer?: ComponentChildren;
  class?: string;
  /** 看得到後面的圖（預覽用）：背景不變暗。 */
  clear?: boolean;
  /** 可以拖動標題列移開。 */
  movable?: boolean;
}

export function Dialog({ title, onClose, children, footer, class: extra, clear, movable }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  const drag = useDrag(ref);
  useEffect(() => {
    const dialog = ref.current as HTMLDialogElement;
    const before = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (before instanceof HTMLElement && before.isConnected) before.focus();
    };
  }, []);
  return (
    <dialog
      ref={ref}
      class={["dialog", clear && "clear", movable && "movable", extra].filter(Boolean).join(" ")}
      aria-labelledby={id}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      // 按在背景上（不是由內往外拖選文字）才關閉
      // mousedown 並取消預設行為：否則同一次點擊會把剛還原的焦點又移走
      onMouseDown={(event) => {
        if (event.target !== event.currentTarget) return;
        event.preventDefault();
        onClose();
      }}
      onKeyDown={(event) => event.stopPropagation()}
    >
      <header class="dialog-head" {...(movable && drag)}>
        <h2 id={id}>{title}</h2>
        <IconButton label="關閉" onClick={onClose}>
          <X {...ICON} />
        </IconButton>
      </header>
      <div class="dialog-body">{children}</div>
      {footer && <footer class="dialog-foot">{footer}</footer>}
    </dialog>
  );
}
