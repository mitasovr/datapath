import {Worktrees} from "./Worktrees";
import {TokenChart} from "./TokenChart";
import {useEffect, useMemo, useState} from "react";
import query from "../graphql/detail.graphql";
import styles from "./sessions.module.css";

const tabs = ["Conversation","Timeline","Files","Skills","Tools","Agents","Usage"];
const number = n => String(n ?? "—").replace(/\B(?=(\d{3})+(?!\d))/g, ",");
const sum = (rows, key) => rows.reduce((total,row) => total + (row[key] || 0),0);
const duration = ms => ms < 1000 ? ms+" ms" : ms < 60000 ? (ms/1000).toFixed(1)+" s" :
  Math.floor(ms/60000)+"m "+Math.floor(ms/1000%60)+"s";
const labels = {user:"You",assistant:"Codex",command:"Command",file:"File",skill:"Skill",tool:"Tool",agent:"Agent"};
const pageSize = 8;

async function post(url, payload) {
  const response = await fetch(url,{method:"POST",headers:{"Content-Type":"application/json"},
    body:JSON.stringify(payload)});
  if (!response.ok) throw Error();
  return response.json();
}

function useDetail(id) {
  const [result, setResult] = useState({busy:true});
  useEffect(() => {
    if (!id) return;
    let active = true;
    async function read() {
      try {
        const {data,errors} = await post("/graphql",{query,variables:{id}});
        const list = data?.codex__history__detail;
        if (errors?.length || !Array.isArray(list)) throw Error();
        const row = list[0];
        if (row && row.thread_id !== id) throw Error();
        if (active) setResult({busy:false,rows:JSON.parse(row?.items || "[]"),stamp:row?.refreshed_at});
      } catch {
        if (active) setResult({busy:false,error:"Could not load session details. Try again."});
      }
    }
    read();
    return () => {active=false;};
  },[id]);
  return result;
}

function groupItems(rows) {
  const groups = new Map();
  for (const row of rows) {
    const key = JSON.stringify([row.text,row.details,row.masked_command,row.action,row.evidence,row.status,row.worktree]);
    const entry = groups.get(key);
    if (entry) {
      entry.count++;
      entry.last=row.turn;
    } else groups.set(key,{...row,count:1,last:row.turn});
  }
  return [...groups.values()];
}

function organize(records,id) {
  const streams = {threads:[],turns:[],items:[],token_usage:[]};
  for (const {stream,data} of records || []) {
    if (data?.thread_id === id && Object.hasOwn(streams,stream)) streams[stream].push(data);
  }
  const meta = streams.threads[0] || {};
  const turns = streams.turns.map((t,i)=>({...t,turn:i+1,events:[],samples:[]}));
  const index = new Map(turns.map(t=>[t.turn_id,t]));
  const items = streams.items.map(item => {
    const turn = index.get(item.turn_id);
    turn?.events.push(item);
    return {...item,turn:turn?.turn};
  });
  for (const sample of streams.token_usage) index.get(sample.turn_id)?.samples.push(sample);
  const usage = turns.filter(t=>t.samples.length).map(t=>({...t,
    total:sum(t.samples,"total_tokens"),input:sum(t.samples,"input_tokens"),output:sum(t.samples,"output_tokens")}));
  const grouped = (...kinds) => groupItems(items.filter(row=>kinds.includes(row.kind)));
  const lists = {
    Conversation:items.filter(i=>i.kind==="user" || i.kind==="assistant"),
    Timeline:items, Files:grouped("file"), Skills:grouped("skill"), Tools:grouped("tool","command"),
    Agents:grouped("agent"), Usage:usage,
  };
  return {meta,turns,lists,tokens:streams.token_usage,usageMax:usage.reduce((m,t)=>Math.max(m,t.total),1)};
}

function Text({text}) {
  const [part,setPart] = useState(0);
  const size=2200;
  return <div className={styles.transcript}>
    {text.slice(part*size,(part+1)*size)}
    {text.length>size && <div className={styles.parts}>
      {part>0 && <button onClick={()=>setPart(part-1)}>Earlier</button>}
      <span>Part {part+1} of {Math.ceil(text.length/size)}</span>
      {(part+1)*size<text.length && <button onClick={()=>setPart(part+1)}>Continue</button>}
    </div>}
  </div>;
}

function CommandDetails({details,command}) {
  const [expanded,toggle]=useState(false);
  const title=expanded ? "Hide command details" : "Show command details";
  return <div className={styles.commandDetails}>
    <button aria-label={title} onClick={()=>toggle(!expanded)}>{expanded ? "▾ " : "▸ "}{title}</button>
    {expanded && <div>
      {details && <code>{details}</code>}
      {command && <Text text={command}/>}
      <span>{command ? "Detected secrets are masked. Review before sharing." : "Summary only. Refresh to load command text."}</span>
    </div>}
  </div>;
}

function Entry({row,tab,date,max}) {
  if (tab==="Usage") return <article className={styles.entry}>
    <div className={styles.byline}><strong>Turn {row.turn}</strong><span>{row.model || row.samples[0]?.model}</span>
      <span>{row.at && date(row.at)}</span><strong>{number(row.total)} tokens</strong></div>
    <svg width="100%" height="8">
      <rect width="100%" height="8" fill="#edf2ef" rx="4"/>
      <rect width={100*row.total/max+"%"} height="8" fill="#25815d" rx="4"/>
    </svg>
    <div className={styles.date}>{number(row.input)} input · {number(sum(row.samples,"cached_input_tokens"))} cached · {number(row.output)} output · {number(sum(row.samples,"reasoning_output_tokens"))} reasoning</div>
  </article>;
  return <article className={styles.entry+" "+(row.kind==="user" ? styles.question : "")}>
    <div className={styles.byline}>
      <strong>{labels[row.kind] || row.kind}</strong>
      {row.turn && <span>Turn {row.turn}{row.last && row.last!==row.turn ? "–"+row.last : ""}</span>}
      {row.at && <span>{date(row.at)}</span>}
      {row.worktree && <code className={styles.eventTree}>{row.worktree}</code>}
      {row.action && <span>{row.action.slice(0,120)}</span>}
      {row.status && <span className={row.status==="failed" ? styles.failed : ""}>{row.status}</span>}
      {row.exit_code != null && <span>Exit {row.exit_code}</span>}
      {row.duration_ms != null && <span>{duration(row.duration_ms)}</span>}
      {row.evidence && row.evidence!=="Recorded" && <span className={styles.hint}>{row.evidence}</span>}
      {row.count>1 && <strong>× {row.count}</strong>}
    </div>
    <Text text={row.text || ""}/>
    {(row.details || row.masked_command) && <CommandDetails details={row.details} command={row.masked_command}/>}
  </article>;
}

function Activity({data,date}) {
  const [tab,setTab] = useState("Conversation");
  const [page,setPage] = useState(0);
  const [turn,setTurn] = useState(null);
  const {meta,turns,lists,tokens,usageMax} = data;
  const rows = turn ? lists[tab].filter(r=>r.turn===turn) : lists[tab];
  const pages = Math.ceil(rows.length/pageSize);
  const current=Math.min(page,Math.max(0,pages-1));
  const select = name => {setTab(name);setPage(0);setTurn(null);};
  const details = [
    ["Model",meta.model || turns.find(t=>t.model)?.model],["Effort",meta.reasoning_effort],
    ["Branch",meta.git_branch],["Commit",meta.git_sha?.slice(0,10)],["Provider",meta.model_provider],
    ["Approval",meta.approval_mode],["CLI",meta.cli_version],["Source",meta.source],["Role",meta.agent_role],
    ["Parent",meta.parent_id],["History",meta.history_mode],
  ];
  return <>
    <div className={styles.metrics}>
      {[["Turns",turns.length],["Messages",lists.Conversation.length],["Files",new Set(lists.Files.map(i=>i.text)).size],
        ["Tokens",tokens.length ? sum(tokens,"total_tokens") : meta.tokens_used]].map(([label,value])=>
        <div key={label}><span>{label}</span><strong>{number(value)}</strong></div>)}
    </div>
    <div className={styles.facts}>{details.filter(([,v])=>v).map(([label,v])=>
      <span key={label}>{label} <strong>{v}</strong></span>)}</div>
    <TokenChart data={data} Entry={Entry} date={date} number={number} labels={labels}/>
    <section>
      <nav className={styles.tabs}>{tabs.map(name=>
        <button key={name} onClick={()=>select(name)} className={name===tab ? styles.selected : ""}>
          {name} <b>{lists[name].length}</b>
        </button>)}</nav>
      {(tab==="Conversation" || tab==="Timeline") && turns.length>0 && <div className={styles.turns}>
        <button onClick={()=>select(tab)}>All turns</button>
        {turn && turn>1 && <button onClick={()=>{setTurn(turn-1);setPage(0);}}>← Previous turn</button>}
        {turn!==turns.length && <button onClick={()=>{setTurn(turn ? turn+1 : 1);setPage(0);}}>{turn ? "Next turn →" : "By turn →"}</button>}
        {turn!==turns.length && <button onClick={()=>{setTurn(turns.length);setPage(0);}}>Latest turn</button>}
        {turn && <span>Turn {turn} of {turns.length} · {turns[turn-1]?.status} {turns[turn-1]?.duration_ms!=null && "· "+duration(turns[turn-1].duration_ms)}</span>}
      </div>}
      {["Skills","Files","Tools"].includes(tab) && <div className={styles.help}>Inferred entries come from command text. A reference does not confirm that a file was read or changed.</div>}
      {tab==="Usage" && <div className={styles.help}>Recorded tokens per turn. Cached tokens are part of input and reasoning tokens are part of output.</div>}
      {!rows.length && <p>No {tab.toLowerCase()} entries recorded for this selection.</p>}
      {rows.slice(current*pageSize,(current+1)*pageSize).map((row,i)=>
        <Entry key={[tab,turn,current,i].join("-")} row={row} tab={tab} max={usageMax} date={date}/>)}
      {pages>1 && <footer><span>Page {current+1} of {pages}</span>
        {current>0 && <button onClick={()=>setPage(0)}>First</button>}
        {current>0 && <button onClick={()=>setPage(current-1)}>Previous</button>}
        {current+1<pages && <button onClick={()=>setPage(current+1)}>Next</button>}
        {current+1<pages && <button onClick={()=>setPage(pages-1)}>Last</button>}
      </footer>}
    </section>
  </>;
}

export function Detail({session,loading,back,date}) {
  const id = session?.id;
  const {rows,busy,error,stamp} = useDetail(id);
  const data = useMemo(()=>organize(rows,id),[rows,id]);
  return <div className={styles.detail}>
    <header>
      <button onClick={back}>← Sessions</button>
      {stamp && <span>Synced {date(stamp)}</span>}
    </header>
    {!id ? <p>{loading ? "Loading sessions…" : "This session is not in the local catalog."}</p> : <>
      <small>{session.project || "CODEX"} / {session.archived ? "ARCHIVED" : "ACTIVE"}</small>
      <h1>{session.name || "Session "+id.slice(-8)}</h1>
      <div className={styles.facts}><code>{id}</code>
        {session.created_at && <span>Created {date(session.created_at)}</span>}
        {session.updated_at && <span>Updated {date(session.updated_at)}</span>}</div>
      <Worktrees trees={session.worktrees} date={date}/>
      {stamp && session.updated_at > Date.parse(stamp) && <div className={styles.help}>This session has newer activity. Refresh the session list to load it.</div>}
      {error && <p role="alert">{error} {stamp && "Showing the last successful snapshot."}</p>}
      {rows?.length ? <Activity data={data} date={date}/> :
        <p>{busy ? "Reading the selected session…" : "No local history is available for this session."}</p>}
    </>}
  </div>;
}
