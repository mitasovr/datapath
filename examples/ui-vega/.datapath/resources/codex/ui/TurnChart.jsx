import {useMemo,useState} from "react";
import styles from "./sessions.module.css";

const colors=["#258562","#e89a43","#4784cf","#9564c3","#aab6bd"];
const names=["Cached input","Uncached input","Output excluding reasoning","Reasoning","Unclassified"];
const line="#18324a", accent="#be4055";
const size=16;
const percent=n=>n==null?"—":(100*n).toFixed(1)+"%";

function breakdown(turn) {
  const {samples,events}=turn;
  const sum=key=>samples.length && samples.every(s=>Number.isFinite(s[key]) && s[key]>=0)
    ? samples.reduce((n,s)=>n+s[key],0) : null;
  const input=sum("input_tokens"), output=sum("output_tokens");
  const cached=sum("cached_input_tokens"), reasoning=sum("reasoning_output_tokens");
  const knownInput=input!=null && cached!=null && cached<=input;
  const knownOutput=output!=null && reasoning!=null && reasoning<=output;
  const total=sum("total_tokens") ?? (input!=null && output!=null ? input+output : null);
  const parts=[knownInput?cached:null,knownInput?input-cached:null,
    knownOutput?output-reasoning:null,knownOutput?reasoning:null];
  const known=parts.reduce((n,v)=>n+(v??0),0);
  parts.push(total>known?total-known:null);
  const compactions=events.filter(e=>e.action==="ContextCompaction");
  return {turn,total,parts,input,output,ratio:knownInput && input>0?cached/input:null,
    compactions,others:events.filter(e=>e.action!=="ContextCompaction")};
}

function TurnDetails({row,close,number,date}) {
  const {turn,parts,input,output,total,ratio}=row;
  return <div className={styles.overlay}>
    <div className={styles.scrim} onClick={close}/>
    <section className={styles.eventCard} role="dialog" aria-label="Turn details">
      <div className={styles.cardHead}>
        <div><small>{turn.at && date(turn.at)}</small><h2>Turn {turn.turn}</h2></div>
        <button aria-label="Close turn details" onClick={close}>Close ×</button>
      </div>
      <div className={styles.cardStats}><span>Input</span><strong>{number(input)}</strong></div>
      {parts.map((n,i)=>i===4 && !n ? null :
        <div className={styles.cardStats} key={i}><span>{names[i]}</span><strong>{number(n)}</strong></div>)}
      <div className={styles.cardStats}><span>Output including reasoning</span><strong>{number(output)}</strong></div>
      <div className={styles.cardStats}><span>Cache hit rate</span><strong>{percent(ratio)}</strong></div>
      <div className={styles.cardStats}><span>Total tokens</span><strong>{number(total)}</strong></div>
    </section>
  </div>;
}

export function TurnChart({data,number,date,compact,showEvents}) {
  const all=useMemo(()=>data.turns.map(breakdown),[data]);
  const [offset,setOffset]=useState(0);
  const [selected,select]=useState(null);
  if (!all.length) return null;
  const start=Math.min(offset,Math.floor((all.length-1)/size)*size);
  const rows=all.slice(start,start+size);
  const peak=all.reduce((m,r)=>Math.max(m,r.total||0,r.parts.reduce((n,v)=>n+(v??0),0)),1);
  const step=704/Math.max(4,rows.length);
  const x=i=>58+step*(i+.5);
  const y=f=>212-172*f;
  const width=Math.min(56,step*.65);
  return <section className={styles.tokenChart}>
    <div className={styles.chartHeader}><strong>Tokens by turn</strong>
      <span>Turns {start+1}–{start+rows.length} of {all.length}</span></div>
    <div className={styles.turnLegend}>
      {names.map((name,i)=>i===4 && !all.some(r=>r.parts[4])?null:
        <span key={name}><svg width="12" height="12"><rect width="12" height="12" rx="3" fill={colors[i]}/></svg>{name}</span>)}
      <span><svg width="22" height="12"><path d="M0 6H22" stroke={line} strokeWidth="2"/><circle cx="11" cy="6" r="4" fill={line}/></svg>Cache hit rate</span>
      <span><svg width="12" height="12"><path d="M6 0L12 6L6 12L0 6Z" fill={accent}/></svg>Context compaction</span>
    </div>
    <div className={styles.turnScroll}>
      <svg viewBox="0 0 820 280" width="100%" aria-label="Token breakdown and cache hit rate by turn">
        {[0,.25,.5,.75,1].map(f=><g key={f}>
          <line x1="58" x2="762" y1={y(f)} y2={y(f)} stroke="#dbe5e1"/>
          <text x="50" y={y(f)+4} textAnchor="end">{compact(Math.round(peak*f))}</text>
          <text x="772" y={y(f)+4}>{100*f}%</text>
        </g>)}
        {rows.map((r,i)=>{
          const num=r.turn.turn;
          let height=0;
          function marker(events,label,cy,diamond) {
            if (!events.length) return null;
            return <g role="button" aria-label={"Turn "+num+" "+label} onClick={()=>showEvents(events,num)}>
              <title>{events.length+" "+label+" · Turn "+num}</title>
              <circle cx={x(i)} cy={cy} r="15" fill="transparent"/>
              {diamond ? <path transform={"translate("+x(i)+" "+cy+")"} d="M0 -10L10 0L0 10L-10 0Z" fill={accent}/> :
                <><circle cx={x(i)} cy={cy} r="13" fill="#234c68"/>
                <text x={x(i)} y={cy+4} fill="white" textAnchor="middle">{events.length>99?"99+":events.length}</text></>}
            </g>;
          }
          return <g key={num}>
            {r.parts.map((value,k)=>{
              if(!value) return null;
              height+=value;
              return <rect key={k} x={x(i)-width/2} y={y(height/peak)} width={width} height={172*value/peak} fill={colors[k]}/>;
            })}
            <text x={x(i)} y="232" textAnchor="middle">{num}</text>
            {r.total==null && <text x={x(i)} y="204" textAnchor="middle">—</text>}
            {!!r.compactions.length && <line x1={x(i)} x2={x(i)} y1="26" y2="212" stroke={accent}/>}
            {marker(r.compactions,"context compaction",15,true)}
            {marker(r.others,"events",258,false)}
          </g>;
        })}
        {rows.map((r,i)=>r.ratio==null?null:<g key={i}>
          {rows[i-1]?.ratio!=null && <line x1={x(i-1)} y1={y(rows[i-1].ratio)} x2={x(i)} y2={y(r.ratio)} stroke={line} strokeWidth="2.5"/>}
          <circle cx={x(i)} cy={y(r.ratio)} r="5" stroke="white" strokeWidth="2" fill={line}/>
        </g>)}
        {rows.map((r,i)=><g key={i} role="button" aria-label={"Turn "+r.turn.turn+" token details"} onClick={()=>select(r)}>
          <title>{"Turn "+r.turn.turn+" · "+number(r.total)+" tokens · Cache "+percent(r.ratio)}</title>
          <rect x={x(i)-step/2} y="32" width={step} height="206" fill="transparent"/>
        </g>)}
      </svg>
    </div>
    <div className={styles.chartHint}>Select a bar for token details, a numbered circle for events or a diamond for context compaction. Gaps indicate unavailable cache rates.</div>
    {all.length>size && <div className={styles.kinds}>
      <button disabled={!start} onClick={()=>setOffset(start-size)}>← Previous</button>
      <button disabled={start+size>=all.length} onClick={()=>setOffset(start+size)}>Next →</button>
      <button disabled={start+size>=all.length} onClick={()=>setOffset(Math.floor((all.length-1)/size)*size)}>Latest turns</button>
    </div>}
    {selected && all.includes(selected) && <TurnDetails row={selected} number={number} date={date} close={()=>select(null)}/>}
  </section>;
}
