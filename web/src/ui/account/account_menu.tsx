/** 頂欄的帳號選單：目前是誰、改密碼、登出。 */
import { CircleUser, KeyRound, LogOut } from "lucide-preact";

import { ICON } from "../common/icon_button";
import { MenuItem, Popover } from "../common/popover";
import type { Services } from "../services";

const SMALL = { ...ICON, size: 16 } as const;

export function AccountMenu({ services }: { services: Services }) {
  const { user } = services;
  return (
    <Popover label="帳號" hint={`帳號：${user.username}`} align="end" trigger={<CircleUser {...ICON} />}>
      <p class="account-name">
        {user.username}
        {user.role === "admin" && <span class="muted">管理者</span>}
      </p>
      <MenuItem icon={<KeyRound {...SMALL} />} onSelect={() => (services.dialog.value = { kind: "password" })}>
        變更密碼
      </MenuItem>
      <MenuItem icon={<LogOut {...SMALL} />} onSelect={() => void services.signOut()}>
        登出
      </MenuItem>
    </Popover>
  );
}
