/** 登入畫面。帳號只能由管理者在主機上建立，所以沒有註冊。 */
import { useState } from "preact/hooks";

import { createApiClient, type AuthUser } from "../../data";
import { accountProblem } from "./problem";

export function LoginForm({ unreachable, onSignedIn }: { unreachable: boolean; onSignedIn: (user: AuthUser) => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState(unreachable ? "無法連線到伺服器" : "");

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget as HTMLFormElement);
    setBusy(true);
    setProblem("");
    try {
      const request = { username: String(form.get("username")).trim(), password: String(form.get("password")) };
      await onSignedIn(await createApiClient().login(request));
    } catch (error) {
      setProblem(accountProblem(error));
      setBusy(false);
    }
  };

  return (
    <main class="login">
      <form aria-label="登入" onSubmit={(event) => void submit(event)}>
        <h1>kstock</h1>
        <label>
          帳號
          <input name="username" autocomplete="username" autocapitalize="none" spellcheck={false} maxLength={32} required autofocus />
        </label>
        <label>
          密碼
          <input name="password" type="password" autocomplete="current-password" maxLength={128} required />
        </label>
        <button type="submit" class="shell-primary" disabled={busy}>
          {busy ? "登入中…" : "登入"}
        </button>
        {problem && <p role="alert">{problem}</p>}
      </form>
    </main>
  );
}
