/** 第一次開啟的操作提示；按過「知道了」就不再出現（這台裝置）。 */
import { useState } from "preact/hooks";

import { readLocal, writeLocal } from "../common/local_json";

export const FIRST_RUN_KEY = "kstock.first-run";

export function FirstRun() {
  const [shown, setShown] = useState(() => readLocal(FIRST_RUN_KEY) !== "done");
  if (!shown) return null;
  const touch = window.matchMedia("(pointer: coarse)").matches;
  const tips = touch ? ["點上方搜尋框換標的", "單指平移、雙指縮放", "長按看那一根的數值"] : ["直接打字換標的", "滾輪縮放、拖曳平移", "按 ? 看全部快捷鍵"];
  return (
    <aside class="shell-tips" aria-label="操作提示">
      <ul>
        {tips.map((tip) => (
          <li key={tip}>{tip}</li>
        ))}
      </ul>
      <button
        type="button"
        onClick={() => {
          writeLocal(FIRST_RUN_KEY, "done");
          setShown(false);
        }}
      >
        知道了
      </button>
    </aside>
  );
}
