/** 自動播放：依速度逐根前進，走不動就停。 */
import { signal } from "@preact/signals";

/** 每秒幾根。 */
export const SPEEDS = [0.5, 1, 3, 10] as const;
export type Speed = (typeof SPEEDS)[number];

/** step 回傳 false 表示已經走到底。 */
export function createPlayer(step: () => boolean) {
  const playing = signal(false);
  const speed = signal<Speed>(1);
  let timer: ReturnType<typeof setInterval> | undefined;

  const pause = () => {
    clearInterval(timer);
    playing.value = false;
  };
  const play = () => {
    clearInterval(timer);
    playing.value = true;
    timer = setInterval(() => {
      if (!step()) pause();
    }, 1000 / speed.peek());
  };
  return {
    playing,
    speed,
    play,
    pause,
    toggle: () => (playing.peek() ? pause() : play()),
    setSpeed(next: Speed): void {
      speed.value = next;
      if (playing.peek()) play();
    },
  };
}

/** 隨機起點：前面留一段歷史可看、後面留一段可走。 */
export function randomDate(dates: ArrayLike<number>, random: () => number = Math.random): number | null {
  if (dates.length === 0) return null;
  const margin = Math.min(120, Math.floor(dates.length / 4));
  return dates[margin + Math.floor(random() * (dates.length - 2 * margin))] ?? null;
}
