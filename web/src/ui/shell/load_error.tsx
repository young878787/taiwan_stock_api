/** 圖表載入失敗：找不到標的、連不上伺服器、其他，各給下一步。 */
import { openPalette } from "../command/keys";
import type { Services } from "../services";
import type { LoadState } from "../workspace/controller";

export function LoadError({ services, error }: { services: Services; error: Extract<LoadState, { kind: "error" }> }) {
  return (
    <div class="overlay error" role="alert">
      <p>{error.message}</p>
      {error.reason === "missing" ? (
        <button type="button" onClick={() => openPalette(services)}>
          搜尋其他標的
        </button>
      ) : (
        <button type="button" onClick={() => services.openSymbol(services.chart.requested.peek())}>
          重試
        </button>
      )}
    </div>
  );
}
