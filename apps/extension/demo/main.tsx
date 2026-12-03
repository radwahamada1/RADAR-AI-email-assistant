/** Demo entry: the real side panel (App) driven by fictional data, for screenshots. */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import "./demo.css";
import { App } from "../src/sidepanel/App";
import { demoApi } from "./data";

const theme = new URLSearchParams(location.search).get("theme") === "dark" ? "dark" : "light";
document.documentElement.dataset.theme = theme;

const container = document.getElementById("root");
if (!container) throw new Error("#root missing");
createRoot(container).render(
  <StrictMode>
    <App api={demoApi(theme)} />
  </StrictMode>,
);
