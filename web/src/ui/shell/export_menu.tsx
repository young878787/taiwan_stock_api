/** 頂欄的「匯出」選單；手機併進「更多」。 */
import { ClipboardCopy, Download, FileDown, GitCompareArrows, ImageDown, MoreVertical } from "lucide-preact";

import { ICON } from "../common/icon_button";
import { MenuItem, Popover } from "../common/popover";
import { keyText } from "../drawing/shortcuts";
import type { Services } from "../services";
import { copyImageProblem } from "./clipboard";

const SMALL = { ...ICON, size: 16 } as const;

function ExportItems({ services }: { services: Services }) {
  const { exporter } = services;
  const problem = copyImageProblem();
  return (
    <>
      <MenuItem icon={<ImageDown {...SMALL} />} hint={keyText("Alt+S")} onSelect={() => void exporter.saveImage()}>
        下載圖片
      </MenuItem>
      <MenuItem icon={<ClipboardCopy {...SMALL} />} disabled={problem !== null} title={problem ?? undefined} onSelect={() => void exporter.copyImage()}>
        複製圖片
      </MenuItem>
      <MenuItem icon={<FileDown {...SMALL} />} onSelect={() => exporter.saveCsv("visible")}>
        下載 CSV（畫面範圍）
      </MenuItem>
      <MenuItem icon={<FileDown {...SMALL} />} onSelect={() => exporter.saveCsv("all")}>
        下載 CSV（全部）
      </MenuItem>
    </>
  );
}

export function ExportMenu({ services }: { services: Services }) {
  return (
    <Popover label="匯出" align="end" trigger={<Download {...ICON} />}>
      <ExportItems services={services} />
    </Popover>
  );
}

/** 手機的「更多」。 */
export function MoreMenu({ services }: { services: Services }) {
  return (
    <Popover label="更多" align="end" trigger={<MoreVertical {...ICON} />}>
      <MenuItem icon={<GitCompareArrows {...SMALL} />} onSelect={() => (services.dialog.value = { kind: "compare" })}>
        比較
      </MenuItem>
      <ExportItems services={services} />
    </Popover>
  );
}
