/** 蓋在圖表區上的繪圖操作介面。本層不接滑鼠，只有浮動列與面板接。 */
import type { Services } from "../services";
import { ContextMenu } from "./context_menu";
import { FavoritesBar } from "./favorites_bar";
import { SettingsPanel } from "./settings_panel";
import { ShortcutsHelp } from "./shortcuts_help";
import { StyleBar } from "./style_bar";

export function DrawingOverlay({ services, onIndicators }: { services: Services; onIndicators: () => void }) {
  const { drawing } = services;
  const { favorites, favoritesClosed } = drawing.prefs.value;
  const ready = drawing.ready.value;
  const item = ready ? drawing.selectedItem.value : null;
  const tab = drawing.settings.value;
  const target = drawing.context.value;
  return (
    <div class="drawing-overlay">
      {ready && favorites.length > 0 && !favoritesClosed && <FavoritesBar services={services} />}
      {item && <StyleBar key={`bar-${item.tool}`} services={services} item={item} />}
      {item && tab && <SettingsPanel key={item.id} services={services} item={item} tab={tab} />}
      {target && <ContextMenu services={services} target={target} onIndicators={onIndicators} />}
      {drawing.help.value && <ShortcutsHelp onClose={() => (drawing.help.value = false)} />}
    </div>
  );
}
