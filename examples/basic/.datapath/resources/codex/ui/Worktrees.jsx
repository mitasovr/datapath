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

const comparisons = {
  no_remote:"No remote refs",
  shallow:"Shallow history",
  unborn:"No commits yet",
};

function GitStatus({tree}) {
  const count = tree.unpushed;
  const known = Number.isInteger(count);
  const title = "Commits on HEAD absent from all locally known remote branches at last sync. Refresh does not fetch from Git.";
  return <div className={styles.gitStatus}>
    <span className={tree.dirty ? styles.gitWarning : undefined}
      title="Staged, unstaged or untracked changes at last sync">
      {tree.dirty === true ? "Changes" : tree.dirty === false ? "Clean" : "Status unknown"}
    </span>
    <span className={count > 0 ? styles.gitWarning : undefined} title={title}>
      {known ? count+" unpushed" : comparisons[tree.comparison] || "Push status unknown"}
    </span>
  </div>;
}

export function TreeCell({trees, open}) {
  const tree = trees?.[0];
  return <div className={styles.treeCell}>
    {tree ? <>
      <TreeLink tree={tree}>{tree.name}</TreeLink>
      {trees.length>1 && <button className={styles.moreTrees} onClick={open}
        title="View all worktrees">+{trees.length-1}</button>}
      <span className={styles.branch} title={tree.branch}>{tree.branch}</span>
      <GitStatus tree={tree}/>
    </> : <span className={styles.date}>—</span>}
  </div>;
}

export function Worktrees({trees,date}) {
  if (!trees?.length) return null;
  return <section className={styles.trees}>
    <div className={styles.treeHeader}><small>GIT WORKTREES</small><span>Local snapshot · No Git fetch</span></div>
    {trees.map(tree => <article key={tree.path} className={styles.treeRow}>
      <div>
        <div className={styles.byline}><strong>{tree.repo} · {tree.name}</strong>
          <code>{tree.branch}</code></div>
        <TreeLink tree={tree}><code>{tree.path}</code></TreeLink>
        <GitStatus tree={tree}/>
      </div>
      <div className={styles.treeActivity}>
        <strong>{tree.commands} {tree.commands===1 ? "command" : "commands"}</strong>
        {tree.first!=null && <span>{date(tree.first)}{tree.last!==tree.first && " – "+date(tree.last)}</span>}
      </div>
    </article>)}
  </section>;
}
