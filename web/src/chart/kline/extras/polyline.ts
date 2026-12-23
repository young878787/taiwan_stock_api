/** 折線：逐段給點，單獨一點畫圓點（函式庫的內建折線會整個漏畫）。 */
export interface Dot {
  x: number;
  y: number;
}

export function strokeLine(ctx: CanvasRenderingContext2D, segments: readonly (readonly Dot[])[], color: string, width: number): void {
  ctx.strokeStyle = color;
  ctx.fillStyle = color;
  ctx.lineWidth = width;
  ctx.lineJoin = "round";
  // 函式庫畫完最新價的虛線不會還原
  ctx.setLineDash([]);
  ctx.beginPath();
  for (const points of segments) points.forEach(({ x, y }, i) => (i === 0 ? ctx.moveTo(x, y) : ctx.lineTo(x, y)));
  ctx.stroke();
  for (const [only, more] of segments) {
    if (!only || more) continue;
    ctx.beginPath();
    ctx.arc(only.x, only.y, Math.max(1.5, width), 0, Math.PI * 2);
    ctx.fill();
  }
}
