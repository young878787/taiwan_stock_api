/** 副圖右上角的按鈕：上下移、收合、最大化、移除（第二期 W1）。指標與籌碼副圖共用。 */
import type { FunctionComponent } from "preact";

import type { PaneView } from "../../chart";
import type { Services } from "../services";

export const PaneButtons: FunctionComponent<{ services: Services; pane: PaneView; name: string }> = () => null;
