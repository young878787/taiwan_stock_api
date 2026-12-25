/** 登入關卡：確認是誰之後才建立看盤終端。連不上伺服器時，以上次登入者的本機資料開啟。 */
import type { ComponentChildren } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";

import { adoptLegacy, ApiError, createApiClient, createLocalJson, onUserChange, rememberedUser, rememberUser, type AuthUser } from "../../data";
import { activate, openAccount } from "./current";
import { LoginForm } from "./login_form";

/** 伺服器沒有回應時，等這麼久就改用本機資料。 */
const CHECK_TIMEOUT_MS = 5000;
const PREFERENCES_TIMEOUT_MS = 3000;

type Phase = "checking" | "sign-in" | "unreachable" | "ready";

const wait = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

export function AccountGate({ children }: { children: ComponentChildren }) {
  const [phase, setPhase] = useState<Phase>("checking");
  /** 這一頁代表誰；null＝還沒登入。 */
  const shown = useRef<string | null>(null);

  const enter = async (user: AuthUser, online: boolean) => {
    const store = createLocalJson();
    if (user.role === "admin") adoptLegacy(store, user.user_id);
    shown.current = user.user_id;
    rememberUser(store, user);
    const account = openAccount(user);
    activate(account);
    if (online) await Promise.race([account.preferences.load(), wait(PREFERENCES_TIMEOUT_MS)]);
    setPhase("ready");
  };

  const check = async () => {
    const store = createLocalJson();
    try {
      await enter(await createApiClient().getMe(AbortSignal.timeout(CHECK_TIMEOUT_MS)), true);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) {
        rememberUser(store, null);
        return setPhase("sign-in");
      }
      const last = rememberedUser(store);
      if (last) await enter(last, false);
      else setPhase("unreachable");
    }
  };

  useEffect(() => {
    // 登入前還不知道這個人選的主題，先跟著系統
    document.documentElement.dataset.theme = window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
    void check();
    return onUserChange((userId) => {
      if (userId !== shown.current) location.reload();
    });
  }, []);

  if (phase === "ready") return <>{children}</>;
  if (phase === "checking") return null;
  return <LoginForm unreachable={phase === "unreachable"} onSignedIn={(user) => enter(user, true)} />;
}
