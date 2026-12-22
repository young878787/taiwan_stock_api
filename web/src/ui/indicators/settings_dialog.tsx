/** 指標設定對話框：改動只進 services.preview（圖上立即看到），按「確定」才存版面；其他關法都還原。 */
import { useEffect, useId, useState } from "preact/hooks";

import { catalog, defaultParams } from "../../indicators/catalog";
import { IndicatorParamsForm } from "../../indicators/IndicatorParamsForm";
import type { IndicatorParams } from "../../indicators/types";
import { Dialog } from "../common/dialog";
import type { Services } from "../services";
import { replaceIndicator } from "../state/layout_edit";
import type { Item } from "./edit";
import { StyleFields } from "./style_fields";

interface Props {
  services: Services;
  index: number;
  onClose: () => void;
}

export function IndicatorSettingsDialog({ services, index, onClose }: Props) {
  const { layouts, preview, chart, notify } = services;
  const layout = layouts.current.value;
  const [original] = useState(() => layout?.indicators[index]);
  const [draft, setDraft] = useState(original);
  const [valid, setValid] = useState(true);
  // 恢復預設時重掛欄位，丟掉打到一半的文字
  const [resets, setResets] = useState(0);
  const form = useId();
  const spec = catalog.indicators.find((s) => s.id === original?.id);
  const missing = !original || !spec;

  useEffect(() => {
    // 隱藏中的指標在設定期間先顯示，才看得到改了什麼
    if (layout && original && draft) preview.value = replaceIndicator(original, { ...draft, visible: true }, index)(layout).indicators;
  }, [layout, draft]);
  useEffect(() => {
    if (missing) onClose();
    return () => {
      preview.value = null;
    };
  }, []);
  if (missing || !draft) return null;

  const save = () => {
    if (!valid) return;
    if (JSON.stringify(draft) !== JSON.stringify(original)) {
      const edit = replaceIndicator(original, draft, index);
      if (layout && edit(layout) === layout) notify("這個指標已在別處改過，沒有存檔");
      else layouts.update(edit);
    }
    onClose();
  };
  const reset = () => {
    const next: Item = { ...draft, params: defaultParams(draft.id) };
    delete next.style;
    delete next.line;
    setDraft(next);
    setValid(true);
    setResets(resets + 1);
  };
  const shown = chart.legend.value.info?.indicators.find((i) => i.index === index)?.colors;

  return (
    <Dialog
      title={spec.name}
      class="ind-settings"
      clear
      movable
      onClose={onClose}
      footer={
        <>
          <button type="button" class="text-button" onClick={reset}>
            恢復預設
          </button>
          <span class="spacer" />
          <button type="button" onClick={onClose}>
            取消
          </button>
          <button type="submit" form={form} class="ind-primary" disabled={!valid}>
            確定
          </button>
        </>
      }
    >
      <form
        id={form}
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          save();
        }}
      >
        {spec.params.length > 0 && (
          <section>
            <h3>參數</h3>
            <IndicatorParamsForm
              key={resets}
              indicatorId={spec.id}
              params={draft.params as IndicatorParams}
              onChange={(params) => {
                setValid(params !== null);
                if (params) setDraft({ ...draft, params });
              }}
            />
          </section>
        )}
        <section>
          <h3>樣式</h3>
          <StyleFields spec={spec} item={draft} shown={shown} onChange={(next: Item) => setDraft(next)} />
        </section>
        <details>
          <summary>說明</summary>
          <p>{spec.summary}</p>
          <p class="ind-formula">{spec.formula}</p>
        </details>
      </form>
    </Dialog>
  );
}
