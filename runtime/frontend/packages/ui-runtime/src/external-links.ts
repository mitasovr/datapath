// Only the host can set data-external. Never put a navigable external href in the resource.
export function externalLinks(root: HTMLElement) {
  let dialog: HTMLDialogElement | undefined;

  function activate(event: Event) {
    const path = event.composedPath();
    if (path[0] !== event.target || (event.target as Node).getRootNode() !== root.getRootNode()) {
      // A click in a nested placement must not activate an enclosing page link.
      if ((event.type === "click" || event.type === "auxclick") &&
          path.some(node => node instanceof HTMLAnchorElement && root.contains(node))) event.preventDefault();
      return;
    }
    if (event instanceof KeyboardEvent && (event.key !== "Enter" || event.repeat)) return;
    if (event.type === "auxclick" && (event as MouseEvent).button !== 1) return;
    const link = event.target instanceof Element && event.target.closest<HTMLAnchorElement>("a[data-external]");
    if (!link || !link.dataset.external || !root.contains(link)) return;
    event.preventDefault();
    if (dialog?.open) return;

    const url = new URL(link.dataset.external);
    const web = url.protocol === "http:" || url.protocol === "https:";
    const panel = document.createElement("dialog");
    dialog = panel;
    panel.className = "dp-external";
    panel.lang = "ru";
    panel.setAttribute("aria-label", "Открытие ссылки");
    const title = document.createElement("h2");
    title.textContent = "Открыть ссылку?";
    const message = document.createElement("p");
    message.textContent = web
      ? "Страница откроется в новой вкладке."
      : "Браузер может передать адрес другому приложению. Проверьте ссылку перед открытием.";
    const address = document.createElement("div");
    address.dir = "ltr";
    const origin = document.createElement("strong");
    const heading = web ? url.origin : url.protocol;
    origin.textContent = heading;
    address.append(origin, url.href.slice(heading.length));
    const actions = document.createElement("footer");
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.autofocus = true;
    cancel.textContent = "Отмена";
    cancel.onclick = () => panel.close();
    const ok = document.createElement("a");
    ok.href = url.href;
    ok.target = "_blank";
    ok.rel = "noopener noreferrer";
    ok.textContent = "OK";
    ok.onclick = () => panel.close();
    ok.onauxclick = event => { if (event.button === 1) panel.close(); };
    actions.append(cancel, ok);
    panel.append(title, message, address, actions);
    panel.onclose = () => panel.remove();
    document.body.append(panel);
    panel.showModal();
  }

  const events = ["click", "auxclick", "keydown"];
  for (const type of events) root.addEventListener(type, activate, true);
  return () => {
    for (const type of events) root.removeEventListener(type, activate, true);
    dialog?.close();
    dialog?.remove();
  };
}
