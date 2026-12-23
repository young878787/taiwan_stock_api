/** 圖層順序的四個選項（樣式列與右鍵選單共用）。 */
import { ArrowDown, ArrowUp, BringToFront, SendToBack } from "lucide-preact";

import type { LayerMove } from "../../chart";
import { ICON } from "../common/icon_button";
import { MenuItem } from "../common/popover";

const MOVES = [
  ["front", "移到最上層", BringToFront],
  ["forward", "上移一層", ArrowUp],
  ["backward", "下移一層", ArrowDown],
  ["back", "移到最下層", SendToBack],
] as const;

export const LayerItems = ({ onMove }: { onMove: (move: LayerMove) => void }) => (
  <>
    {MOVES.map(([move, name, Icon]) => (
      <MenuItem key={move} icon={<Icon {...ICON} size={16} />} onSelect={() => onMove(move)}>
        {name}
      </MenuItem>
    ))}
  </>
);
