import { render } from "preact";

import { App } from "./ui/app";
import { createServices } from "./ui/services";
import "./styles/base.css";
import "./styles/workspace.css";
import "./styles/system.css";

const root = document.getElementById("app");
if (root) render(<App services={createServices()} />, root);
