/** 手機寬度，與 workspace.css 的斷點相同：側欄是抽屜，圖上的小按鈕改到抽屜與指令面板操作。 */
export const isNarrow = (): boolean => window.matchMedia("(max-width: 760px)").matches;
