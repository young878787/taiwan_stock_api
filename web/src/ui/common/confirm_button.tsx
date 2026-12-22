/** 要按兩次才執行的按鈕（刪除全部）；移開焦點或過幾秒就恢復。 */
import type { ComponentChildren, JSX } from "preact";
import { useEffect, useState } from "preact/hooks";

const ARMED_MS = 4000;

type Props = Omit<JSX.IntrinsicElements["button"], "type" | "onClick" | "onBlur"> & {
  /** 第二次按之前顯示的文字。 */
  confirm: ComponentChildren;
  onConfirm: () => void;
  children: ComponentChildren;
};

export function ConfirmButton({ confirm, onConfirm, children, class: extra, ...rest }: Props) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return;
    const timer = setTimeout(() => setArmed(false), ARMED_MS);
    return () => clearTimeout(timer);
  }, [armed]);
  return (
    <button
      type="button"
      class={`${typeof extra === "string" ? extra : ""} ${armed ? "danger armed" : ""}`}
      onBlur={() => setArmed(false)}
      onClick={(event) => {
        if (armed) onConfirm();
        // 在選單裡時，第一次按不收合
        else event.stopPropagation();
        setArmed(!armed);
      }}
      {...rest}
    >
      {armed ? confirm : children}
    </button>
  );
}
