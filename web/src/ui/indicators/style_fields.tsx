/** 指標設定的「樣式」：每個輸出一列，調顏色、粗細、線型；柱狀依漲跌上色，不給改。 */
import { useState } from "preact/hooks";

import { isBar } from "../../indicators/catalog";
import type { IndicatorSpec } from "../../indicators/types";
import { Popover } from "../common/popover";
import { DashControl, Palette, WidthControl } from "../drawing/style_controls";
import type { Item } from "./edit";

const LINE = { width: 1, widths: [1, 2, 3, 4] } as const;
type LineStyle = NonNullable<Item["line"]>[string];

function HexField({ value, onPick }: { value: string; onPick: (color: string) => void }) {
  const [draft, setDraft] = useState<string | null>(null);
  const text = draft ?? value;
  const invalid = !/^#?[0-9a-f]{6}$/i.test(text);
  return (
    <label class="custom-color">
      色碼
      <input
        class="ind-hex"
        value={text}
        maxLength={7}
        spellcheck={false}
        aria-invalid={invalid}
        onInput={(event) => {
          const typed = event.currentTarget.value.trim();
          setDraft(typed);
          if (/^#?[0-9a-f]{6}$/i.test(typed)) onPick(`#${typed.replace("#", "").toLowerCase()}`);
        }}
        // 按 Enter 是打完色碼，不是送出整個對話框
        onKeyDown={(event) => event.key === "Enter" && event.preventDefault()}
        onBlur={() => setDraft(null)}
      />
    </label>
  );
}

interface Props {
  spec: IndicatorSpec;
  item: Item;
  /** 圖上目前的顏色；沒設定過的輸出用它顯示。 */
  shown: Record<string, string> | undefined;
  onChange: (item: Item) => void;
}

export function StyleFields({ spec, item, shown, onChange }: Props) {
  const bars = spec.pane === "volume" ? [{ name: "volume", label: "成交量" }] : [];
  return (
    <ul class="ind-styles">
      {[...bars, ...spec.outputs].map(({ name, label = name }) => {
        if (name === "volume" || isBar(name)) {
          return (
            <li key={name}>
              <span>{label}</span>
              <span class="muted">依漲跌上色</span>
            </li>
          );
        }
        const color = item.style?.[name] ?? shown?.[name] ?? "#4c6ef5";
        const setColor = (next: string) => onChange({ ...item, style: { ...item.style, [name]: next } });
        const line = item.line?.[name];
        const setLine = (next: LineStyle) => onChange({ ...item, line: { ...item.line, [name]: { ...line, ...next } } });
        return (
          <li key={name} role="group" aria-label={label}>
            <span>{label}</span>
            <Popover label={`顏色：${color}`} keepOpen align="end" trigger={<span class="ind-color" style={{ background: color }} />}>
              <Palette value={color} onPick={setColor} />
              <HexField value={color} onPick={setColor} />
            </Popover>
            <WidthControl style={line} traits={LINE} onChange={({ width }) => width !== undefined && setLine({ width })} />
            <DashControl style={line} onChange={({ dash }) => dash !== undefined && setLine({ dash })} />
          </li>
        );
      })}
    </ul>
  );
}
