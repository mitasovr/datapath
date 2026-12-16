// @vitest-environment happy-dom
import { expect, test } from "vitest";
import { mountResourceRoot } from "./resource-worker-styles";

test("isolates each mount, resets inherited styles and preserves the original CSS", () => {
  const host = document.createElement("section");
  const styles = `
    @import "https://example.org/a.css";
    :host { --accent: red }
    @media (min-width: 1px) { button { position: fixed; color: var(--accent) } }
    button { color: red; background-image: url(/bad); padding: 8px }
  `;
  const root = mountResourceRoot(host, styles);
  expect(root.parentNode).toBe(host.shadowRoot);
  expect(root.style.getPropertyValue("all")).toBe("initial");
  const css = host.shadowRoot!.querySelector("style")!.textContent!;
  expect(css).toBe(styles);
  expect(host.style.getPropertyValue("contain")).toBe("");
  const next = mountResourceRoot(host);
  expect(next.parentNode).toBe(host.shadowRoot);
  expect(root.parentNode).toBeNull();
  expect(host.shadowRoot!.textContent).not.toContain("red");
});
