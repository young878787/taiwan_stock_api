/** 量化研究頁的掛載點：開啟時才下載。 */
import { useEffect, useState } from "preact/hooks";

import type { Services } from "./services";

type Page = (typeof import("../research"))["ReportsView"];

export function ResearchPane({ services }: { services: Services }) {
  const [Page, setPage] = useState<Page | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    import("../research").then(
      (module) => setPage(() => module.ReportsView),
      () => setFailed(true),
    );
  }, []);

  return (
    <div class="research">
      {Page ? <Page api={services.api} /> : <p role={failed ? "alert" : "status"}>{failed ? "研究頁載入失敗，請重新整理" : "載入研究頁…"}</p>}
    </div>
  );
}
