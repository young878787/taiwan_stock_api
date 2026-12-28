/** 背景讀取的時機：分頁看得到才定時讀，隱藏時暫停，回前景立即補讀。寫入不經過這裡。 */

export const isVisible = (): boolean => typeof document === "undefined" || document.visibilityState !== "hidden";

/** 分頁隱藏時等到回前景（或取消）；看得到時立即通過。 */
export function untilVisible(signal: AbortSignal): Promise<void> {
  if (isVisible() || signal.aborted) return Promise.resolve();
  return new Promise((resolve) => {
    const check = () => {
      if (!isVisible() && !signal.aborted) return;
      document.removeEventListener("visibilitychange", check);
      signal.removeEventListener("abort", check);
      resolve();
    };
    document.addEventListener("visibilitychange", check);
    signal.addEventListener("abort", check);
  });
}

export interface Polling {
  /** 需要最新狀態：正在讀就等那一次，它失敗才再讀一次（可能早於恢復連線）。 */
  check(): void;
  /** 不管有沒有正在讀，立即再讀一次。 */
  force(): Promise<void>;
  /** immediate＝false：剛讀過，先等一個週期。 */
  start(immediate?: boolean): void;
  stop(): void;
}

/** 讀完才開始算下一次的時間，所以不會重疊。run 自己處理錯誤，回傳有沒有讀到。 */
export function createPolling(run: () => Promise<boolean>, intervalMs: number): Polling {
  let timer: ReturnType<typeof setTimeout> | undefined;
  let started = false;
  let running = 0;
  let again = false;

  const schedule = () => {
    clearTimeout(timer);
    if (started && running === 0 && isVisible()) timer = setTimeout(check, intervalMs);
  };
  const force = async (): Promise<void> => {
    clearTimeout(timer);
    running += 1;
    const ok = await run();
    running -= 1;
    if (running > 0) return;
    const retry = again && !ok && started && isVisible();
    again = false;
    if (retry) await force();
    else schedule();
  };
  function check(): void {
    if (running > 0) again = true;
    else void force();
  }
  const onVisibility = () => {
    if (isVisible()) check();
    else clearTimeout(timer);
  };

  return {
    check,
    force,
    start(immediate = true): void {
      started = true;
      if (typeof document !== "undefined") document.addEventListener("visibilitychange", onVisibility);
      if (immediate) check();
      else schedule();
    },
    stop(): void {
      started = false;
      clearTimeout(timer);
      if (typeof document !== "undefined") document.removeEventListener("visibilitychange", onVisibility);
    },
  };
}
