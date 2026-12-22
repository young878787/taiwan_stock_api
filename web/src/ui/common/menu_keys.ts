/** 選單的鍵盤操作：方向鍵、Home／End 在項目間移動，Tab 留在選單內。 */
const ITEMS = '[role^="menuitem"]:not(:disabled)';

export const menuItems = (menu: HTMLElement): HTMLElement[] => [...menu.querySelectorAll<HTMLElement>(ITEMS)];

/** 打開時的焦點：目前選取的項目，沒有就第一個。 */
export function focusMenu(menu: HTMLElement): void {
  const items = menuItems(menu);
  (items.find((item) => item.getAttribute("aria-checked") === "true") ?? items[0])?.focus({ preventScroll: true });
}

export function onMenuKeyDown(event: KeyboardEvent, menu: HTMLElement): void {
  const items = menuItems(menu);
  const at = items.indexOf(document.activeElement as HTMLElement);
  const target =
    event.key === "ArrowDown" || (event.key === "Tab" && !event.shiftKey)
      ? items[(at + 1) % items.length]
      : event.key === "ArrowUp" || event.key === "Tab"
        ? items[(at <= 0 ? items.length : at) - 1]
        : event.key === "Home"
          ? items[0]
          : event.key === "End"
            ? items.at(-1)
            : undefined;
  if (!target) return;
  event.preventDefault();
  event.stopPropagation();
  target.focus();
}
