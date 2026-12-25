/** 變更自己的密碼；成功後其他裝置要重新登入，這個瀏覽器不用。 */
import { useState } from "preact/hooks";

import { Dialog } from "../common/dialog";
import type { Services } from "../services";
import { accountProblem } from "./problem";

const MIN_LENGTH = 8;

export function PasswordDialog({ services, onClose }: { services: Services; onClose: () => void }) {
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState("");

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    const form = new FormData(event.currentTarget as HTMLFormElement);
    const [current, next, again] = ["current", "next", "again"].map((name) => String(form.get(name))) as [string, string, string];
    if (next !== again) return setProblem("兩次輸入的新密碼不同");
    setBusy(true);
    setProblem("");
    try {
      await services.api.changePassword({ current_password: current, new_password: next });
      services.notify("密碼已變更，其他裝置要重新登入");
      onClose();
    } catch (error) {
      setProblem(accountProblem(error));
      setBusy(false);
    }
  };

  return (
    <Dialog title="變更密碼" onClose={onClose}>
      <form class="account-form" onSubmit={(event) => void submit(event)}>
        <input type="text" name="username" autocomplete="username" value={services.user.username} readOnly hidden />
        <label>
          目前的密碼
          <input name="current" type="password" autocomplete="current-password" maxLength={128} required />
        </label>
        <label>
          新密碼（至少 {MIN_LENGTH} 個字）
          <input name="next" type="password" autocomplete="new-password" minLength={MIN_LENGTH} maxLength={128} required />
        </label>
        <label>
          再輸入一次新密碼
          <input name="again" type="password" autocomplete="new-password" minLength={MIN_LENGTH} maxLength={128} required />
        </label>
        {problem && <p role="alert">{problem}</p>}
        <button type="submit" class="shell-primary" disabled={busy}>
          變更密碼
        </button>
      </form>
    </Dialog>
  );
}
