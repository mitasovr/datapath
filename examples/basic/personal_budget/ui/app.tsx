import {createRoot} from "react-dom/client";
import "./app.css";

function PersonalBudget() {
  return <main>
    <h1>Personal Budget</h1>
    <a href="/uploader">Go to file upload <span aria-hidden="true">→</span></a>
  </main>;
}

declare const window: Window & {readonly resourcePath: string};
const path = window.resourcePath;
createRoot(document.body).render(
  path === "/" ? <PersonalBudget/> : <p role="alert">Route not found: {path}</p>
);
