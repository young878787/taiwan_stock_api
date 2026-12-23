/** 載入骨架：座標格線與淡色 K 棒輪廓。150 ms 後才由 CSS 顯示，熱切換時不閃。 */

const COUNT = 40;
const STEP = 12;
/** 固定的起伏，不是真實走勢。 */
const CANDLES = Array.from({ length: COUNT }, (_, i) => {
  const middle = 100 - i * 0.9 + Math.sin(i / 3.2) * 22 + Math.sin(i * 1.7) * 6;
  const body = 6 + Math.abs(Math.sin(i * 2.3)) * 16;
  return { x: i * STEP + 2, middle, body, wick: body + 6 + Math.abs(Math.cos(i * 1.9)) * 14 };
});

export function Skeleton({ symbol }: { symbol: string }) {
  return (
    <div class="overlay shell-skeleton" role="status">
      <svg viewBox={`0 0 ${COUNT * STEP} 200`} preserveAspectRatio="none" aria-hidden="true">
        {CANDLES.map(({ x, middle, body, wick }) => (
          <g key={x}>
            <rect x={x + 3.5} y={middle - wick / 2} width="1" height={wick} />
            <rect x={x} y={middle - body / 2} width="8" height={body} />
          </g>
        ))}
      </svg>
      <span>載入中 {symbol}</span>
    </div>
  );
}
