import { render } from "preact";
import { useState } from "preact/hooks";

import { AccountGate } from "./ui/account/gate";
import { App } from "./ui/app";
import { createServices } from "./ui/services";
import "@fontsource-variable/inter/wght.css";
import "@fontsource/huninn/400.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/workspace.css";
import "./styles/drawing.css";
import "./styles/watchlist.css";
import "./styles/replay.css";
import "./styles/system.css";
import "./styles/nav.css";
import "./styles/indicators.css";
import "./styles/extras.css";
import "./styles/command.css";
import "./styles/account.css";

/** 登入後才會掛上：狀態與服務屬於目前登入的人。 */
function Terminal() {
  const [services] = useState(createServices);
  return <App services={services} />;
}

const root = document.getElementById("app");
if (root) {
  render(
    <AccountGate>
      <Terminal />
    </AccountGate>,
    root,
  );
}
