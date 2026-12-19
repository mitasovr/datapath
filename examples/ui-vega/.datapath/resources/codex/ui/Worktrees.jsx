import styles from "./sessions.module.css";

function editorURL(path) {
  if (typeof path !== "string" || !path.startsWith("/") || /[\x00-\x1f\x7f\\]/.test(path)) return;
  const parts = path.slice(1).split("/");
  if (parts.some(part => !part || part === "." || part === "..")) return;
  return "vscode://file/" + parts.map(part => encodeURIComponent(part)).join("/") + "/";
}

function TreeLink({tree, children}) {
  const href = editorURL(tree.path);
  if (!href) return <span>{children}</span>;
  return <a className={styles.treeLink} href={href} title={"Open in VS Code · " + tree.path}
    aria-label={"Open " + tree.repo + " · " + tree.name + " in VS Code"}>
    {children}<span aria-hidden="true">↗</span>
  </a>;
}

export function TreeCell({trees, open}) {
  const tree = trees?.[0];
  return <div className={styles.treeCell}>
    {tree ? <>
      <TreeLink tree={tree}>{tree.name}</TreeLink>
      {trees.length>1 && <button className={styles.moreTrees} onClick={open}
        title="View all worktrees">+{trees.length-1}</button>}
      <span className={styles.branch} title={tree.branch}>{tree.branch}</span>
    </> : <span className={styles.date}>—</span>}
  </div>;
}

export function Worktrees({trees,date}) {
  if (!trees?.length) return null;
  return <section className={styles.trees}>
    <div className={styles.treeHeader}><small>GIT WORKTREES</small><span>Branch at last sync</span></div>
    {trees.map(tree => <article key={tree.path} className={styles.treeRow}>
      <div>
        <div className={styles.byline}><strong>{tree.repo} · {tree.name}</strong>
          <code>{tree.branch}</code></div>
        <TreeLink tree={tree}><code>{tree.path}</code></TreeLink>
      </div>
      <div className={styles.treeActivity}>
        <strong>{tree.commands} {tree.commands===1 ? "command" : "commands"}</strong>
        {tree.first!=null && <span>{date(tree.first)}{tree.last!==tree.first && " – "+date(tree.last)}</span>}
      </div>
    </article>)}
  </section>;
}
