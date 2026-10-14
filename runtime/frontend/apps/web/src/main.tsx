import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { ResourceRenderer } from "@datapath/ui-runtime";
import resource from "virtual:datapath-resource";
import "./styles.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ResourceRenderer resource={resource} />
  </StrictMode>,
);
