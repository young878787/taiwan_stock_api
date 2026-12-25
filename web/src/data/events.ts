/**
 * 線條改動通知與盤中行情（SSE）。同源 HTTP/1.1 的連線數有上限，所以多個分頁只由一個持有連線
 * （Web Lock 選出，關閉後自動由下一個接手），其餘經 BroadcastChannel 收到轉發。
 */
import type { LiveQuotesResponse } from "./types/market";
import type { DrawingEvent } from "./types/user";

export interface EventFeedOptions {
  onEvent: (event: DrawingEvent) => void;
  onQuote: (quotes: LiveQuotesResponse) => void;
  /** 連線（重新）建立：斷線期間的事件不補送，要自行取一次增量。 */
  onConnect: () => void;
  /** 只和同一個人的分頁共用連線。 */
  userId: string;
  baseUrl?: string;
}

type Message = { type: "event"; event: DrawingEvent } | { type: "quote"; quotes: LiveQuotesResponse } | { type: "connect" };

const PATH = "/api/v2/user/events";
export const eventChannel = (userId: string): string => `kstock-events-${userId}`;
/** 伺服器回錯誤（非斷線）時 EventSource 會永久關閉，由這裡重建。 */
const REOPEN_MIN_MS = 3_000;
const REOPEN_MAX_MS = 60_000;

/** 回傳關閉函式。 */
export function openEventFeed({ onEvent, onQuote, onConnect, userId, baseUrl = "" }: EventFeedOptions): () => void {
  const name = eventChannel(userId);
  const stop = new AbortController();
  const channel = typeof BroadcastChannel === "undefined" ? null : new BroadcastChannel(name);
  const deliver = (message: Message) => {
    if (message.type === "event") onEvent(message.event);
    else if (message.type === "quote") onQuote(message.quotes);
    else onConnect();
  };
  if (channel) channel.onmessage = (event: MessageEvent<Message>) => deliver(event.data);
  const publish = (message: Message) => {
    deliver(message);
    channel?.postMessage(message);
  };

  const hold = (): Promise<void> =>
    new Promise((resolve) => {
      let source: EventSource | null = null;
      let timer: ReturnType<typeof setTimeout> | undefined;
      let delay = REOPEN_MIN_MS;
      const open = () => {
        source = new EventSource(`${baseUrl}${PATH}`);
        source.onopen = () => {
          delay = REOPEN_MIN_MS;
          publish({ type: "connect" });
        };
        source.addEventListener("drawings", (event) => {
          publish({ type: "event", event: JSON.parse((event as MessageEvent<string>).data) as DrawingEvent });
        });
        source.addEventListener("quote", (event) => {
          publish({ type: "quote", quotes: JSON.parse((event as MessageEvent<string>).data) as LiveQuotesResponse });
        });
        source.onerror = () => {
          if (source?.readyState !== EventSource.CLOSED) return;
          timer = setTimeout(open, delay);
          delay = Math.min(delay * 2, REOPEN_MAX_MS);
        };
      };
      open();
      stop.signal.addEventListener("abort", () => {
        clearTimeout(timer);
        source?.close();
        resolve();
      });
    });

  if (navigator.locks && channel) navigator.locks.request(name, { signal: stop.signal }, hold).catch(() => {});
  else void hold();

  return () => {
    stop.abort();
    channel?.close();
  };
}
