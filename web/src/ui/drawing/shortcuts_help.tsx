/** 快捷鍵說明（按 ? 開啟）。用原生 dialog：焦點留在裡面、Esc 關閉、關閉後焦點歸位。 */
import { X } from "lucide-preact";
import { useEffect, useRef } from "preact/hooks";

import { IconButton } from "../common/icon_button";
import { SHORTCUTS } from "./shortcuts";

export function ShortcutsHelp({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null);
  useEffect(() => dialog.current?.showModal(), []);
  return (
    <dialog
      ref={dialog}
      class="shortcuts"
      aria-label="快捷鍵"
      onClose={onClose}
      // 內容都在內層：點到 dialog 本身就是點到背景
      onClick={(event) => event.target === event.currentTarget && dialog.current?.close()}
      onKeyDown={(event) => event.stopPropagation()}
    >
      <div class="shortcuts-body">
        <header>
          <h2>快捷鍵</h2>
          <IconButton label="關閉快捷鍵說明" onClick={() => dialog.current?.close()}>
            <X size={16} aria-hidden />
          </IconButton>
        </header>
        <div class="shortcut-groups">
          {SHORTCUTS.map(({ name, keys }) => (
            <section key={name}>
              <h3>{name}</h3>
              <dl>
                {keys.map(([key, action]) => (
                  <div key={key}>
                    <dt>{action}</dt>
                    <dd>
                      <kbd>{key}</kbd>
                    </dd>
                  </div>
                ))}
              </dl>
            </section>
          ))}
        </div>
      </div>
    </dialog>
  );
}
