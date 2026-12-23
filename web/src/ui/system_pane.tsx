/** 系統頁的掛載點：開啟時才下載；看盤首屏不需要它的程式與字。 */
import { useEffect, useState } from "preact/hooks";

import type { Services } from "./services";

type Page = (typeof import("./system/system_page"))["SystemPage"];

export function SystemPane({ services }: { services: Services }) {
  const [Page, setPage] = useState<Page | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    import("./system/system_page").then(
      (module) => setPage(() => module.SystemPage),
      () => setFailed(true),
    );
  }, []);

  if (Page) return <Page services={services} />;
  return <p role={failed ? "alert" : "status"}>{failed ? "系統頁載入失敗，請重新整理" : "載入系統頁…"}</p>;
}
