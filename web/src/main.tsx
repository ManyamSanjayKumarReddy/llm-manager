import "@fontsource-variable/geist";
import "@fontsource-variable/geist-mono";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { App } from "./App";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/components.css";
import "./styles/layout.css";
import "./styles/landing.css";
import "./styles/addmodel.css";
import "./styles/containers.css";
import "./styles/fleet.css";
import "./styles/usage.css";
import "./styles/overview.css";
import "./styles/connect.css";
import "./styles/panels.css";
import "./styles/responsive.css";

const root = document.getElementById("root");
if (!root) throw new Error("#root is missing from index.html");
createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
