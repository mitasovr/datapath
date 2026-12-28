import {TurnChart} from "./TurnChart";
import {useMemo,useState} from "react";
import {tokenSeries} from "./tokenSeries";
import styles from "./sessions.module.css";

const compact = n => n>=1e6 ? +(n/1e6).toFixed(2)+"M" : n>=1000 ? +(n/1000).toFixed(1)+"k" : String(n);
const pad = n => String(n).padStart(2,"0");
function clock(at) {
  if (!at || !Number.isFinite(Date.parse(at)) && typeof at!=="number") return "—";
  const d=new Date(at);
  return [d.getHours(),d.getMinutes(),d.getSeconds()].map(pad).join(":");
}

const eventSize=7;
const eventName=(row,labels)=>row.action==="ContextCompaction" ? "Context compaction" : labels[row.kind] || row.kind;
const dots={user:styles.userDot,assistant:styles.assistantDot,file:styles.fileDot,
  skill:styles.skillDot,tool:styles.toolDot,command:styles.commandDot,agent:styles.agentDot};

function EventCard({group,turns,close,Entry,date,number,labels}) {
  const [index,select]=useState(0);
  const rows=group.rows;
  const row=rows[index];
  const turn=turns[row.turn-1];
  const count=rows.length;
  const first=Math.floor(index/eventSize)*eventSize;
  const end=Math.min(first+eventSize,count);
  function jump(target) {
    const disabled=target<0 || target>=count;
    return {disabled,className:disabled ? styles.unavailable : "",onClick:disabled ? undefined : ()=>select(target)};
  }
  const day=event=>clock(event.at)==="—" ? "" : date(event.at).split(" · ")[0];
  return <div className={styles.overlay}>
    <div className={styles.scrim} onClick={close}/>
    <section className={styles.eventCard+(count>1 ? " "+styles.routeCard : "")} role="dialog" aria-label="Event details">
      <div className={styles.cardHead}>
        <div><small>SESSION EVENT</small><h2>{count>1 ? "Event "+(index+1)+" of "+count : eventName(row,labels)}</h2></div>
        <button aria-label="Close event details" onClick={close}>Close ×</button>
      </div>
      <div className={count>1 ? styles.eventLayout : ""}>
        {count>1 && <div className={styles.route}>
          <div className={styles.range}>
            <strong>Events {first+1}–{end} of {count}</strong>
            {count>eventSize && <>
              <button aria-label="Earlier events" {...jump(first-eventSize)}>↑ Earlier</button>
              <button aria-label="Later events" {...jump(end)}>Later ↓</button>
            </>}
          </div>
          {rows.slice(first,end).map((event,i)=>{
            const pos=first+i, active=pos===index;
            const name=eventName(event,labels);
            const color=event.action==="ContextCompaction" ? styles.compactionDot : dots[event.kind];
            return <button key={pos} className={styles.stop+(active?" "+styles.currentStop:"")}
              aria-label={"Event "+(pos+1)+": "+name+(active?" (selected)":"")} onClick={()=>select(pos)}>
              <span className={styles.when}>{day(event)}<strong>{clock(event.at)}</strong></span>
              <span className={styles.rail}><span className={styles.dot+" "+(color||"")}/></span>
              <span className={styles.stopName}><strong>{name}</strong>
                <span>{(event.text || event.action || "").slice(0,100)}</span>
              </span>
            </button>;
          })}
        </div>}
        <div className={styles.eventBody} key={index}>
          <div className={styles.cardStats}>
            <span>{day(row) && day(row)+" · "}{clock(row.at)}</span>
            {turn?.samples.length>0 && <strong>{number(turn.samples.reduce((n,s)=>n+(s.total_tokens||0),0))} tokens in turn {turn.turn}</strong>}
          </div>
          <Entry row={row} tab="Timeline" date={date}/>
        </div>
      </div>
      {count>1 && <footer>
        <button aria-label="Previous event" {...jump(index-1)}>← Previous event</button>
        <button aria-label="Next event" {...jump(index+1)}>Next event →</button>
      </footer>}
    </section>
  </div>;
}

export function TokenChart({data,Entry,date,number,labels}) {
  const [kind,filter]=useState("");
  const [selected,open]=useState(null);
  const events=data.lists.Timeline;
  const series=useMemo(()=>tokenSeries(data.tokens,events,kind),[data,kind]);
  const {start,end,total,path,groups,hasUsage,undated,missing}=series;
  const group=series===selected?.series ? selected.group : null;
  const kinds=Object.keys(labels).filter(key=>events.some(row=>row.kind===key));
  return <>
    <TurnChart data={data} number={number} date={date} compact={compact}
      showEvents={(events,turn)=>open({series,group:{rows:events.map(event=>({...event,turn}))}})}/>
    {!Number.isFinite(start) ? <section className={styles.tokenChart}>No timestamped activity recorded.</section> :
    <section className={styles.tokenChart}>
    <div className={styles.chartHeader}>
      <strong>Token usage</strong>
      <span>{hasUsage ? number(total)+" cumulative tokens" : "No timed token samples"}</span>
    </div>
    <div className={styles.kinds}>
      {["",...kinds].map(key=><button key={key} className={key===kind?styles.selected:""}
        onClick={()=>{filter(key);open(null);}}>{key ? labels[key] : "All events"}</button>)}
    </div>
    <div className={styles.tokenPlot}>
      <div className={styles.tokenCanvas}>
        {hasUsage && <div className={styles.tokenAxis}>
          {[1,0.75,0.5,0.25,0].map(f=><span key={f}>{compact(Math.round(total*f))}</span>)}
        </div>}
        {hasUsage && <>
          <svg className={styles.desktopLine} viewBox="0 0 800 160" width="100%">
            <path d={path+"V160H0Z"} fill="#e1f3ea"/>
            <path d={path} fill="none" stroke="#136c50" strokeWidth="2"/>
          </svg>
          <svg className={styles.mobileLine} viewBox="0 0 320 160" width="100%">
            <g transform="scale(0.4 1)">
              <path d={path+"V160H0Z"} fill="#e1f3ea"/>
              <path d={path} fill="none" stroke="#136c50" strokeWidth="2.5"/>
            </g>
          </svg>
        </>}
        <svg className={styles.eventLayer} width="100%" height="100%">
          {groups.map((g,i)=>{
            const x=(100*g.x).toFixed(3)+"%";
            const y=hasUsage ? (100-100*g.total/(total||1)).toFixed(3)+"%" : "50%";
            const n=g.rows.length;
            const name=n===1 ? "Open "+(labels[g.rows[0].kind] || "event") : "Open "+n+" events";
            return <g key={i} className={styles.marker} role="button" aria-label={name}
              onClick={()=>open({series,group:g})}>
              <title>{clock(g.time)} · {name}</title>
              <circle cx={x} cy={y} r="14" fill="transparent"/>
              <circle cx={x} cy={y} r={n>1?12:7} fill={n>1?"#234c68":"#de762d"} stroke="#fff" strokeWidth="2"/>
              {n>1 && <text x={x} y={y} textAnchor="middle" fill="white">{n>99?"99+":n}</text>}
            </g>;
          })}
        </svg>
      </div>
      <div className={styles.timeAxis}>
        <span>{date(start)}</span>
        {end>start && <span>{date(end)}</span>}
      </div>
    </div>
    <div className={styles.chartHint}>{groups.length ? "Select a marker for details. Numbers group nearby events." : "No timed events for this selection."}
      {undated>0 && " "+undated+" events without a timestamp."}
      {missing>0 && " "+missing+" token samples omitted."}
    </div>
    </section>}
    {group && <EventCard group={group} turns={data.turns} close={()=>open(null)} Entry={Entry}
      date={date} number={number} labels={labels}/>}
  </>;
}
