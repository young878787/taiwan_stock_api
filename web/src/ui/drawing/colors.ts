/** 色票與 #rrggbb[aa] 的拆合。 */
export const SWATCHES: readonly (readonly [string, string])[] = [
  ["藍", "#4c6ef5"],
  ["天藍", "#2f9fd8"],
  ["青", "#0c8599"],
  ["綠", "#157f5f"],
  ["橄欖", "#7a8c1d"],
  ["橘", "#e8890c"],
  ["紅", "#cf3844"],
  ["粉紅", "#d6458b"],
  ["紫", "#8a4fd0"],
  ["棕", "#8d6243"],
  ["深灰", "#3d4354"],
  ["灰", "#858c9c"],
  ["淺藍", "#a9bbff"],
  ["淺天藍", "#9fd8f2"],
  ["淺青", "#93dbe2"],
  ["淺綠", "#98dcc0"],
  ["淺黃", "#f5dc7a"],
  ["淺橘", "#fbc58a"],
  ["淺紅", "#ff9ba1"],
  ["淺粉紅", "#f6b1d2"],
  ["淺紫", "#d2b4f5"],
  ["米", "#d8c4b0"],
  ["淺灰", "#cfd3dd"],
  ["白", "#ffffff"],
];

export const rgbOf = (color: string): string => color.slice(0, 7).toLowerCase();

/** 不透明度（0–100）；沒帶末兩碼＝100。 */
export const opacityOf = (color: string): number => (color.length === 9 ? Math.round((parseInt(color.slice(7), 16) / 255) * 100) : 100);

export const withOpacity = (color: string, percent: number): string =>
  `${rgbOf(color)}${Math.round((Math.min(100, Math.max(0, percent)) / 100) * 255)
    .toString(16)
    .padStart(2, "0")}`;
