/** 開啟指令面板與指標對話框的快捷鍵（第二期 W4）。 */
import type { Services } from "../services";
import type { KeyInput } from "../state/keyboard";

/** handled＝已處理並取消預設行為；type＝已聚焦輸入框，讓這個字元照常落進去；null＝不歸這裡管。 */
export const commandKey: (event: KeyInput, services: Services) => "handled" | "type" | null = () => null;
