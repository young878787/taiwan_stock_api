import { render } from "preact";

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

const root = document.getElementById("app");
if (root) render(<App services={createServices()} />, root);
