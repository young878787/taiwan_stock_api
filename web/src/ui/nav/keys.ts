/** 看盤頁的導覽快捷鍵（第二期 W1）。 */
import type { Services } from "../services";
import type { KeyInput } from "../state/keyboard";

/** 有處理時回傳 true（呼叫端會取消瀏覽器預設行為）。 */
export const navKey: (event: KeyInput, services: Services) => boolean = () => false;

/** Esc：還原最大化的副圖；有做事時回傳 true。 */
export const navEscape: (services: Services) => boolean = () => false;
