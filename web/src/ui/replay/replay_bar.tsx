/** 重播的入口按鈕、選起點提示與控制列（圖表下緣置中）。 */
import { CalendarDays, Dices, Eye, EyeOff, MousePointerClick, Pause, Play, Rewind, SkipForward, StepBack, StepForward, X } from "lucide-preact";
import { useEffect, useRef, useState } from "preact/hooks";

import { daysToIso } from "../../data";
import { ICON, IconButton } from "../common/icon_button";
import { MenuItem, Popover } from "../common/popover";
import type { Services } from "../services";
import { replayKey } from "./keys";
import { SPEEDS } from "./player";

export function ReplayButton({ services }: { services: Services }) {
  const { chart } = services;
  const { replay } = chart;
  const ready = chart.load.value.kind === "ready" && chart.port.value !== null;
  const on = replay.picking.value || replay.date.value !== null;
  return (
    <button type="button" class="text-button" aria-pressed={on} title="K 棒重播：從過去某一天逐根往後走" disabled={!ready} onClick={() => (on ? replay.leave() : replay.pick())}>
      <Rewind {...ICON} />
      <span class="replay-label">重播</span>
    </button>
  );
}

/** 選日期：按「開始」或 Enter 才生效（逐格輸入年月日時的中間值不算）。 */
function DateField({ services, action }: { services: Services; action: string }) {
  const { replay } = services.chart;
  const dates = replay.dates();
  const [value, setValue] = useState(replay.date.peek() ?? "");
  const submit = () => value !== "" && replay.start(value);
  return (
    <span class="replay-date">
      <input
        type="date"
        aria-label="重播日期"
        min={dates ? daysToIso(dates[0] as number) : undefined}
        max={dates ? daysToIso(dates[dates.length - 1] as number) : undefined}
        value={value}
        onInput={(e) => setValue(e.currentTarget.value)}
        onClick={(e) => e.stopPropagation()}
        onKeyDown={(e) => e.key === "Enter" && submit()}
      />
      <button type="button" disabled={value === ""} onClick={submit}>
        {action}
      </button>
    </span>
  );
}

function Picker({ services }: { services: Services }) {
  const { replay } = services.chart;
  return (
    <div class="replay-bar" role="toolbar" aria-label="選擇重播起點">
      <span class="replay-hint">在圖上點一根 K 棒，或選日期</span>
      <DateField services={services} action="開始" />
      <button type="button" class="text-button" onClick={() => replay.startRandom()}>
        <Dices {...ICON} />
        隨機
      </button>
      <IconButton label="取消選擇起點" hint="取消（Esc）" onClick={() => replay.cancelPick()}>
        <X {...ICON} />
      </IconButton>
    </div>
  );
}

function LeavePrompt({ services, count }: { services: Services; count: number }) {
  const { replay } = services.chart;
  // 在搜尋框按 Enter 換標的時，詢問一出現焦點就在「丟棄」上；同一次按鍵（含按住不放）不能順便把它按下去
  const pressed = useRef(false);
  return (
    <div
      class="replay-bar"
      role="alertdialog"
      aria-label="離開重播"
      onKeyPress={(event) => !pressed.current && event.preventDefault()}
      onKeyDown={(event) => {
        if (event.repeat) event.preventDefault();
        else pressed.current = true;
        if (event.key !== "Escape") return;
        event.stopPropagation();
        replay.resolveLeave(null);
      }}
    >
      <span class="replay-hint">重播中畫了 {count} 條線</span>
      {/* 預設丟棄：直接按 Enter 就是這個 */}
      <button type="button" class="primary" ref={(node) => node?.focus()} onClick={() => replay.resolveLeave(false)}>
        丟棄
      </button>
      <button type="button" onClick={() => replay.resolveLeave(true)}>
        保留到圖表
      </button>
      <button type="button" class="text-button" onClick={() => replay.resolveLeave(null)}>
        繼續重播
      </button>
    </div>
  );
}

function Controls({ services }: { services: Services }) {
  const { replay } = services.chart;
  const { player } = replay;
  const playing = player.playing.value;
  const speed = player.speed.value;
  const atEnd = replay.state.value?.atEnd ?? false;
  const saved = replay.showSaved.value;
  return (
    <div class="replay-bar" role="toolbar" aria-label="重播控制">
      <Popover label="跳到日期" trigger={<CalendarDays {...ICON} />}>
        <DateField services={services} action="跳到" />
        <MenuItem icon={<Dices {...ICON} />} onSelect={() => replay.startRandom()}>
          隨機日期
        </MenuItem>
        <MenuItem icon={<MousePointerClick {...ICON} />} onSelect={() => replay.pick()}>
          在圖上點選
        </MenuItem>
      </Popover>
      <span class="divider" />
      <IconButton label="後退一根" hint="後退一根（←）" onClick={() => replay.step(-1)}>
        <StepBack {...ICON} />
      </IconButton>
      <IconButton label={playing ? "暫停" : "播放"} hint={`${playing ? "暫停" : "播放"}（空白鍵或 Shift+↓）`} class="primary" disabled={atEnd} onClick={() => replay.togglePlay()}>
        {playing ? <Pause {...ICON} /> : <Play {...ICON} />}
      </IconButton>
      <IconButton label="前進一根" hint="前進一根（→）" disabled={atEnd} onClick={() => replay.step(1)}>
        <StepForward {...ICON} />
      </IconButton>
      <Popover label="播放速度" triggerClass="text-button" trigger={`${speed} 根/秒`}>
        {SPEEDS.map((value) => (
          <MenuItem key={value} checked={value === speed} onSelect={() => player.setSpeed(value)}>
            每秒 {value} 根
          </MenuItem>
        ))}
      </Popover>
      <span class="divider" />
      <IconButton
        label="顯示原有線條"
        hint={saved ? "隱藏原有線條" : "顯示原有線條（可能是看過後續走勢才畫的）"}
        aria-pressed={saved}
        onClick={() => replay.toggleSaved()}
      >
        {saved ? <Eye {...ICON} /> : <EyeOff {...ICON} />}
      </IconButton>
      <IconButton label="跳到最新" disabled={atEnd} onClick={() => replay.toEnd()}>
        <SkipForward {...ICON} />
      </IconButton>
      <IconButton label="離開重播" onClick={() => replay.leave()}>
        <X {...ICON} />
      </IconButton>
    </div>
  );
}

export function ReplayBar({ services }: { services: Services }) {
  const { replay } = services.chart;
  const onChart = services.route.value.page === "chart";
  const on = replay.date.value !== null;
  const leaving = replay.leaving.value;
  const listening = onChart && on && !leaving && !replay.picking.value;

  useEffect(() => {
    if (!onChart) replay.player.pause();
  }, [onChart, replay]);

  useEffect(() => {
    if (!listening) return;
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const { key, ctrlKey, metaKey, altKey, shiftKey, isComposing } = event;
      // 滑鼠點過的按鈕仍有焦點，但空白鍵要算播放；用 Tab 移過去的才留給按鈕
      const onControl = target?.matches("button:focus-visible, a:focus-visible, [role=menuitemradio]") ?? false;
      const action = replayKey({ key, ctrlKey, metaKey, altKey, shiftKey, isComposing, target }, onControl);
      if (action === null) return;
      // 不往下傳：圖表函式庫把 Shift+←／→ 用來捲動
      event.preventDefault();
      event.stopPropagation();
      if (action === "toggle") {
        if (!event.repeat) replay.togglePlay();
      } else replay.step(action === "forward" ? 1 : -1);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [listening, replay]);

  if (leaving) return <LeavePrompt services={services} count={leaving.count} />;
  if (replay.picking.value) return <Picker services={services} />;
  return on ? <Controls services={services} /> : null;
}
