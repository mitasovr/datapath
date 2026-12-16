export function mountResourceRoot(host: HTMLElement, styles = "") {
  const shadow = host.shadowRoot ?? host.attachShadow({ mode: "open" });
  host.style.isolation = "isolate";
  const sheet = document.createElement("style");
  sheet.textContent = styles;
  const root = document.createElement("div");
  root.style.cssText = "all: initial; display: block; direction: ltr; unicode-bidi: isolate";
  shadow.replaceChildren(sheet, root);
  return root;
}
