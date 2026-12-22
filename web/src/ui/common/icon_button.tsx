/** 只有圖示的按鈕：名稱同時給讀屏與滑鼠提示。 */
import type { ComponentChildren, JSX } from "preact";

type Props = Omit<JSX.IntrinsicElements["button"], "label" | "icon" | "type"> & {
  label: string;
  /** 滑鼠提示要另外寫（例如附快捷鍵）時用。 */
  hint?: string;
  children: ComponentChildren;
};

export function IconButton({ label, hint, children, class: extra, ...rest }: Props) {
  return (
    <button type="button" class={`icon-button ${typeof extra === "string" ? extra : ""}`} aria-label={label} title={hint ?? label} {...rest}>
      {children}
    </button>
  );
}

/** 一般圖示的共同尺寸。 */
export const ICON = { size: 18, strokeWidth: 1.75, "aria-hidden": true } as const;
