import {createRoot} from "react-dom/client";
import "./app.css";

function PersonalBudget() {
  return <main>
    <h1>Personal Budget</h1>
    <a href="/uploader">Go to file upload <span aria-hidden="true">→</span></a>
  </main>;
}

createRoot(document.body).render(<PersonalBudget />);
