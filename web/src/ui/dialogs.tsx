/** 目前開著的對話框；同一時間最多一個。 */
import { PasswordDialog } from "./account/password_dialog";
import { CommandPalette } from "./command/palette";
import type { PaletteMode } from "./command/parse";
import { CompareDialog } from "./extras/compare_dialog";
import { AddIndicatorDialog } from "./indicators/add_dialog";
import { IndicatorSettingsDialog } from "./indicators/settings_dialog";
import { GotoDialog } from "./nav/goto_dialog";
import type { Services } from "./services";

export type DialogState =
  | { kind: "palette"; mode: PaletteMode }
  | { kind: "indicators" }
  /** index＝版面指標清單中的位置。 */
  | { kind: "indicator-settings"; index: number }
  | { kind: "goto" }
  | { kind: "password" }
  | { kind: "compare" };

export function Dialogs({ services, onIndicators }: { services: Services; onIndicators: () => void }) {
  const state = services.dialog.value;
  const close = () => (services.dialog.value = null);
  return (
    <>
      {/* 一直掛著：直接打字開啟時，第一個字（含輸入法）才落得進輸入框 */}
      <CommandPalette services={services} onIndicators={onIndicators} />
      {state?.kind === "indicators" && <AddIndicatorDialog services={services} onClose={close} />}
      {state?.kind === "indicator-settings" && <IndicatorSettingsDialog key={state.index} services={services} index={state.index} onClose={close} />}
      {state?.kind === "goto" && <GotoDialog services={services} onClose={close} />}
      {state?.kind === "password" && <PasswordDialog services={services} onClose={close} />}
      {state?.kind === "compare" && <CompareDialog services={services} onClose={close} />}
    </>
  );
}
