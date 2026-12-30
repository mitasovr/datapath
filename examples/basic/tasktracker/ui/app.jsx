import {useEffect,useMemo,useState} from "react";
import {createRoot} from "react-dom/client";
import query from "../graphql/task-timeline.graphql";
import {buildTaskTrackerModel,projectTaskRows,TASK_STATUSES,STATUS_LABELS,INTERVAL_DURATIONS,formatTimelineDate,taskActivityOpacity} from "./model";
import "./tracker.css";

function toggle(values,key) {
  return values.includes(key) ? values.filter(v=>v!==key) : [...values,key];
}

function Chart({row,start,end}) {
  const x = t => Math.max(0, Math.min(1000, (t-start)*1000/(end-start)));
  const {timeline} = row;
  const spans = timeline.kind==="parent" ? [timeline] : timeline.segments;
  // Group event ticks by color to bound Remote DOM node counts on busy pages.
  const ticks = new Map();
  for (const event of row.events) {
    if (event.at < start || event.at > end) continue;
    const column = Math.round(x(event.at));
    if (!ticks.has(event.status)) ticks.set(event.status, new Set());
    ticks.get(event.status).add(column);
  }
  return <svg viewBox="0 0 1000 36" width="100%" height="36" aria-label={row.title}>
    {spans.map((s,i)=>s.start!=null && s.end>=start && s.start<=end &&
      <rect key={i} className={s.status || "parent"} x={x(s.start)} y="12" height="12" width={Math.max(3,x(s.end)-x(s.start))}/>)}
    {[...ticks].map(([status, columns]) =>
      <path key={status} className={status} stroke="currentColor" strokeWidth="4"
        d={[...columns].map(column => `M${column} 8v20`).join(" ")}/>)}
  </svg>;
}

function readSearch() {
  const params=new URLSearchParams(window.location.search);
  const interval=params.get("interval");
  const status=params.getAll("status").filter(v=>TASK_STATUSES.includes(v));
  return {
    interval:Object.hasOwn(INTERVAL_DURATIONS,interval)?interval:"all",
    status:status.length?status:TASK_STATUSES,
    task:params.getAll("task"),
    detail:params.get("detail"),
  };
}

function trackerLink(changes){
  const url=new URL(window.location.href);
  for(const [name,value] of Object.entries(changes)){
    url.searchParams.delete(name);
    if(value!=null) for(const entry of [].concat(value)) url.searchParams.append(name,entry);
  }
  return url.href;
}

export function Tracker({records}) {
  const model=useMemo(()=>buildTaskTrackerModel(records),[records]);
  const {rows}=model;
  const byId=new Map(rows.map(r=>[r.uuid,r]));
  const [collapsed,fold]=useState([]);
  const [expanded,expand]=useState(true);
  const [page,go]=useState(0);
  const [search,setSearch]=useState(readSearch);
  useEffect(()=>{
    function restore(){setSearch(readSearch());go(0)}
    window.addEventListener("popstate",restore);
    restore();
    return ()=>window.removeEventListener("popstate",restore);
  },[]);
  const {interval="all",status=TASK_STATUSES,task=[],detail}=search;
  const resolve=id=>byId.get(id) || rows.find(r=>r.taskId===id);
  const selected=new Set(task.map(id=>resolve(id)?.uuid).filter(Boolean));
  const current=resolve(detail);
  function change(patch) {
    const href=trackerLink(patch);
    if(href!==window.location.href) window.history.pushState(null,"",href);
    setSearch(readSearch());
    if(!("detail" in patch)) go(0);
  }
  function select(row) {
    change({task:toggle([...selected].map(id=>byId.get(id).taskId),row.taskId)});
  }
  const visible=new Set();
  for(const row of rows) {
    if(!status.includes(row.status)) continue;
    for(let r=row;r && !visible.has(r.uuid);r=byId.get(r.parentUuid)) visible.add(r.uuid);
  }
  const filtered=projectTaskRows(rows,selected).filter(row=>{
    if(!visible.has(row.uuid)) return false;
    for(let r=byId.get(row.parentUuid);r;r=byId.get(r.parentUuid)) if(collapsed.includes(r.uuid)) return false;
    return true;
  });
  const recent=[...rows].sort((a,b)=>b.activityAt-a.activityAt).slice(0,24);
  const end=interval==="all"?model.end:Math.max(...rows.map(r=>r.activityAt));
  const start=interval==="all"?model.start:end-INTERVAL_DURATIONS[interval];
  const size=12;
  const offset=Math.min(page,Math.max(0,Math.ceil(filtered.length/size)-1))*size;
  if(!rows.length) return <p>No tasks to display.</p>;
  return <main>
    <header><h1>Project timeline</h1><button onClick={()=>expand(!expanded)}>{expanded?"Hide":"Show"} recent tasks</button></header>
    <div>{expanded && <section className="cloud" aria-label="Recently changed tasks">
      {recent.map(row=><button key={row.uuid} onClick={()=>select(row)}
        className={[row.status,selected.has(row.uuid)?"active":"",row.totalDescendantCount>5?"large":row.totalDescendantCount?"medium":"","age"+Math.round(taskActivityOpacity(row.activityAt,recent[0].activityAt)*10)].join(" ")}
        title={row.taskId+" "+row.title}>{row.title}</button>)}
    </section>}</div>
    <nav>{Object.keys({all:0,...INTERVAL_DURATIONS}).map(v=><button key={v} className={v===interval?"active":""} onClick={()=>change({interval:v})}>{v==="all"?"All time":v}</button>)}
      {TASK_STATUSES.map(v=><button key={v} className={status.includes(v)?"enabled":"off"} onClick={()=>{const next=toggle(status,v);change({status:next.length?next:TASK_STATUSES})}}><span className={v}>● </span>{STATUS_LABELS[v]}</button>)}
      <span>{!!selected.size && <button onClick={()=>change({task:[]})}>Clear selection ({selected.size})</button>}</span>
    </nav>
    <div><section className="grid" key={JSON.stringify([offset,task,status,interval,collapsed])}>
      <div className="row heading"><strong>Task</strong><strong>Status</strong><strong>Subtree</strong><header>{[0,.5,1].map(t=><span key={t}>{formatTimelineDate(start+(end-start)*t)}</span>)}</header></div>
      {filtered.slice(offset,offset+size).map(r=><div key={r.uuid} className={"row "+(selected.has(r.uuid)?"picked":"")}>
        <div className="task"><span>{"　".repeat(Math.min(6,r.depth))}</span>
          {r.children.length>0 && <button onClick={()=>fold(toggle(collapsed,r.uuid))}>{collapsed.includes(r.uuid)?"▸":"▾"}</button>}
          <button className="id" onClick={()=>select(r)}>{r.taskId}</button>
          <button className="name" title={r.title} onClick={()=>change({detail:r.taskId})}>{r.title}</button>
        </div>
        <span className={r.status}>{STATUS_LABELS[r.status]}</span>
        <span title={Object.entries(r.counts).map(([v,n])=>STATUS_LABELS[v]+": "+n).join(", ")||"Total descendants"}>{r.totalDescendantCount||"—"}</span>
        <Chart row={r} start={start} end={end}/>
      </div>)}
    </section></div>
    <footer><span>{filtered.length?offset+1:0}–{Math.min(filtered.length,offset+size)} of {filtered.length} tasks</span>
      <button onClick={()=>go(0)}>First</button><button onClick={()=>go(Math.max(0,offset/size-1))}>Previous</button>
      <button onClick={()=>{if(offset+size<filtered.length) go(offset/size+1)}}>Next</button>
      <button onClick={()=>go(Math.max(0,Math.ceil(filtered.length/size)-1))}>Last</button></footer>
    <div>{current && <div className="overlay" onClick={()=>change({detail:undefined})}>
      <article role="dialog" onClick={e=>e.stopPropagation()}>
        <header><strong>{current.taskId} · {STATUS_LABELS[current.status]}</strong><button onClick={()=>change({detail:undefined})}>Close</button></header>
        <a href={trackerLink({detail:current.taskId})}>Task permalink</a>
        <h2>{current.title}</h2><p>{current.description?.trim()||"No description provided."}</p>
      </article>
    </div>}</div>
  </main>;
}

function App(){
  const [records,setRecords]=useState();
  const [error,setError]=useState("");
  const [attempt,retry]=useState(0);
  useEffect(()=>{
    async function load(){
      const res=await fetch("/graphql",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({query})});
      if(!res.ok) throw Error("HTTP "+res.status);
      const result=await res.json();
      if(result.errors?.length || !Array.isArray(result.data?.tasktracker__tasks__task_timeline)) throw Error(result.errors?.[0]?.message||"Invalid task data");
      setRecords(result.data.tasktracker__tasks__task_timeline);
    }
    load().catch(e=>setError(String(e)));
  },[attempt]);
  if(error) return <p role="alert">{error}<button onClick={()=>{setError("");retry(attempt+1)}}>Retry</button></p>;
  return records?<Tracker records={records}/>:<p>Loading task tracker…</p>;
}
const path = window.resourcePath;
createRoot(document.body).render(
  path === "/" ? <App/> : <p role="alert">Route not found: {path}</p>
);
