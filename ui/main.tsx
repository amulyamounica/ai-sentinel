import { useEffect, useState, type FormEvent, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider, useQuery } from '@tanstack/react-query'
import { Activity, AlertTriangle, ArrowDownToLine, BarChart3, Bot, ChevronDown, CircleDollarSign, Clock3, Command, Cpu, Database, FlaskConical, Layers3, MessageCircle, Network, Pause, Play, Radar, ScrollText, Send, Shield, Square, X, Zap } from 'lucide-react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { currency, integer, ms, pct } from './format'
import './style.css'

type Summary = {requests:number; errors:number; error_rate:number|null; p95_ms:number|null; tokens:number; cached_tokens:number; cost_usd:number|null; cost_samples:number; quality:number|null; retries:number}
type Group = Summary & {name:string; failure_reasons:Record<string,number>; compute_flops:string|null; compute_samples:number}
type Overview = {summary:Summary; series:(Summary & {time:number})[]; forecast:number|null; bucket_seconds:number; models:Group[]; applications:Group[]}
type EventRow = {id:string; timestamp:string; application:string; environment:string; kind:string; name:string; source:string; model:string; status:string; latency_ms:number; trace_id:string|null; parent_id:string|null; simulated:boolean; metric_value:number|null; metric_unit:string|null; error_type?:string|null; stack_trace?:string|null; retries?:number}
type Incident = {id:string; opened:number; stage:string; application:string; environment:string; source:string; rule:string; title:string; observed:number; baseline:number|null; samples:number; baseline_samples:number; errors:Record<string,number>; models:Record<string,number>; prompt_versions:Record<string,number>; trace_ids:string[]; diagnosis?:string; proposal?:string; test?:Record<string,unknown>; verification?:Record<string,unknown>}
type Driver = {id:string; status:string; capabilities:string[]; accepted:number; failures:number}
type Simulation = {status:string; config:{rate:number; latency_ms:number; seed:number; speed:number}; scenarios:string[]; applications:string[]; faults:{application:string; fault:string; until:number}[]}
type Audit = {time:number; incident_id:string|null; action:string; detail:Record<string,unknown>}
type ChatAnswer = {answer:string; mode:'local'|'openai'; scope:string; notice?:string; incidents:{id:string;title:string;application:string}[]}
type ChatMessage = {role:'user';content:string} | {role:'assistant';content:string;result:ChatAnswer}

const client = new QueryClient({defaultOptions:{queries:{retry:1, staleTime:1500}}})
const timeLabel = (v:number) => new Date(v*1000).toLocaleTimeString([], {hour:'2-digit', minute:'2-digit',hour12:false})
const datetime = (v:number) => new Date(v*1000).toLocaleString()

async function api<T>(path:string, body?:object, method='POST'):Promise<T> {
  const response = await fetch('/api/'+path, body === undefined ? undefined : {
    method, headers:{'Content-Type':'application/json'}, body:JSON.stringify(body),
  })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    throw new Error(typeof error.detail === 'string' ? error.detail : error.detail?.map((d:{msg:string}) => d.msg).join(', ') || 'Request failed ('+response.status+')')
  }
  return response.json()
}
function useData<T>(key:string, enabled=true) {
  return useQuery({queryKey:[key],queryFn:()=>api<T>(key),enabled})
}

const navigation = [
  ['Overview', Radar], ['Applications', Layers3], ['Models', Cpu], ['Traces', Network],
  ['Agents', Bot], ['Incidents', AlertTriangle], ['Quality & security', Shield],
  ['Data sources', Database], ['Audit log', ScrollText],
] as const
type Screen = typeof navigation[number][0]
const driverNames:Record<string,string> = {mock:'Simulation', http:'HTTP ingestion', openai:'OpenAI SDK', otel:'OpenTelemetry'}
const steps = ['Detected','Diagnosed','Proposed','Tested','Approved','Verified']
const stageActions = ['diagnose','repair','test','approve','verify']
const actionLabels = ['Run diagnosis','Create proposal','Validate proposal','Approve remediation','Verify recovery']
const descriptions:Record<Screen,string> = {
  Overview:'Monitor the health, performance and cost of your AI systems.',
  Applications:'Compare telemetry across monitored applications.',
  Models:'Compare model latency, token consumption and estimated cost.',
  Traces:'Inspect requests and their correlated spans.',
  Agents:'Inspect agent runs and tool execution.',
  Incidents:'Diagnose anomalies, validate a fix and verify recovery.',
  'Quality & security':'Track evaluator scores, policy blocks and operational signals.',
  'Data sources':'Configure the simulator and inspect telemetry adapters.',
  'Audit log':'Review recorded incident workflow actions and evidence.',
}

function App() {
  const [screen,setScreen] = useState<Screen>('Overview')
  const [minutes,setMinutes] = useState(30)
  const [source,setSource] = useState('')
  const [application,setApplication] = useState('')
  const [trace,setTrace] = useState('')
  const [incident,setIncident] = useState('')
  const [notice,setNotice] = useState('')
  const [live,setLive] = useState(false)
  const [chatOpen,setChatOpen] = useState(false)
  const filters = new URLSearchParams({source,application}).toString()
  const params = filters+'&minutes='+minutes
  const data = useData<Overview>('overview?'+params)
  const all = useData<Overview>('overview?minutes='+minutes)
  const issues = useData<Incident[]>('incidents?'+filters)
  const drivers = useData<Driver[]>('drivers')
  const mock = useData<Simulation>('simulation')
  const capabilities = useData<{codex:boolean;validation:boolean;chat_openai:boolean}>('capabilities')
  const [pending,setPending] = useState(false)
  const currentIncident = issues.data?.find(i=>i.id===incident)
  const traceRows = useData<EventRow[]>('traces/'+encodeURIComponent(trace), !!trace)
  useEffect(()=>{
    const stream = new EventSource('/api/stream')
    stream.onopen = () => setLive(true)
    stream.onerror = () => setLive(false)
    stream.addEventListener('refresh',()=>void client.invalidateQueries())
    return ()=>stream.close()
  },[])

  async function mutate(path:string, body:object, method?:string) {
    setPending(true)
    setNotice('')
    try {
      await api(path,body,method)
      await client.invalidateQueries()
    } catch (error) {
      setNotice(error instanceof Error ? error.message : String(error))
    } finally {
      setPending(false)
    }
  }
  const openIncidents = (issues.data ?? []).filter(i=>i.stage!=='verified')
  const summary = data.data?.summary
  return <div className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-icon"><Radar size={23}/></span><div>AI Sentinel<small>OBSERVABILITY PLATFORM</small></div></div>
      <div className="nav-label">WORKSPACE</div>
      <nav aria-label="Workspace">{navigation.map(([label,Icon])=>
        <button key={label} className={screen===label?'selected':''} aria-label={label} aria-current={screen===label?'page':undefined} onClick={()=>setScreen(label)}>
          <Icon size={17}/><span>{label}</span>{label==='Incidents' && openIncidents.length>0 && <b>{openIncidents.length}</b>}
        </button>)}</nav>
      <div className="sidebar-bottom"><div className="workspace-icon"><Command size={17}/></div><div><strong>Local workspace</strong><small>AI Sentinel</small></div></div>
    </aside>
    <main>
      <header className="topbar"><span>Workspace <b>/</b> <strong>{screen}</strong></span><div className="top-actions"><div className="top-status"><span className={live?'dot':'dot offline'}/>{live?'Live updates':'Connecting'}</div><button className="button primary" onClick={()=>setChatOpen(true)}><MessageCircle size={17}/> Ask Sentinel</button></div></header>
      <div className="content">
        <div className="heading"><div><div className="kicker"><span className="dot"/>{source==='mock'?'SIMULATED TELEMETRY':'AI OBSERVABILITY'}</div><h1>{screen==='Overview'?'System overview':screen}</h1><p>{descriptions[screen]}</p></div><a className="button secondary" href={'/api/report?'+params}><ArrowDownToLine size={16}/> Export report</a></div>
        {notice && !incident && <div role="alert" className="notice">{notice}<button aria-label="Dismiss" onClick={()=>setNotice('')}><X size={16}/></button></div>}
        {screen!=='Audit log' && screen!=='Data sources' && <div className="filters">
          <label>Source <Select value={source} change={setSource} options={[['','All sources'],...(drivers.data??[]).map(d=>[d.id,driverNames[d.id]??d.id] as [string,string])]}/></label>
          <label>Application <Select value={application} change={setApplication} options={[['','All applications'],...(all.data?.applications??[]).map(a=>[a.name,a.name] as [string,string])]}/></label>
          <label>Window <Select value={String(minutes)} change={v=>setMinutes(Number(v))} options={['5','15','30','60','120'].map(v=>[v,'Last '+v+' minutes'])}/></label>
          {mock.data && !source && <span className="simulation-tag"><FlaskConical size={14}/> Includes simulated telemetry</span>}
        </div>}
        {data.error && <div role="alert" className="notice">{data.error.message}</div>}
        {screen==='Overview' && <><div className="cards">
          <Metric icon={<Activity/>} label="Total requests" value={summary?integer(summary.requests):'—'} detail={summary?integer(summary.errors)+' unsuccessful':'Waiting for telemetry'}/>
          <Metric icon={<Clock3/>} label="P95 latency" value={ms(summary?.p95_ms??null)} detail="95th percentile"/>
          <Metric icon={<AlertTriangle/>} label="Error rate" value={pct(summary?.error_rate??null)} detail={summary?integer(summary.retries)+' retries':'Waiting for telemetry'}/>
          <Metric icon={<Zap/>} label="Tokens consumed" value={summary?integer(summary.tokens):'—'} detail={summary?integer(summary.cached_tokens)+' cached input tokens':'Waiting for telemetry'}/>
          <Metric icon={<CircleDollarSign/>} label="Estimated cost" value={currency(summary?.cost_usd??null)} detail={summary?integer(summary.cost_samples)+' priced requests':'Waiting for telemetry'}/>
        </div>
        <div className="overview-grid"><Panel title="Request activity" description="Traffic and failures across the selected time window."><Traffic data={data.data}/><div className="chart-footer"><span><i/> Requests</span><span><i/> Unsuccessful</span><span>{data.data?.forecast==null?'Forecast requires six populated buckets':integer(data.data.forecast)+' requests forecast next '+Math.round(data.data.bucket_seconds)+'s'}</span></div></Panel>
          <Panel title="Active incidents" description="Anomalies requiring review." action={<button className="text-button" onClick={()=>setScreen('Incidents')}>View all</button>}>
            {openIncidents.length ? <IssueList issues={openIncidents.slice(0,5)} open={setIncident}/> : <div className="empty-issues"><span><Shield size={26}/></span><strong>No active incidents</strong><p>New anomalies will appear here.</p></div>}
          </Panel></div>
        <Panel title="Application performance" description="Request metrics grouped by application."><GroupTable rows={data.data?.applications} onPick={name=>{setApplication(name);setScreen('Traces')}}/></Panel></>}
        {screen==='Applications' && <Panel title="Application performance"><GroupTable rows={data.data?.applications} onPick={name=>{setApplication(name);setScreen('Traces')}}/></Panel>}
        {screen==='Models' && <Panel title="Model performance"><GroupTable rows={data.data?.models}/></Panel>}
        {screen==='Traces' && <><EventTable title="Failed requests" query={'events?kind=request&failed=true&'+params} open={setTrace}/><EventTable query={'events?'+params} open={setTrace}/></>}
        {screen==='Agents' && <><EventTable title="Agent runs" query={'events?kind=agent&'+params} open={setTrace}/><EventTable title="Tool calls" query={'events?kind=tool&'+params} open={setTrace}/></>}
        {screen==='Incidents' && <Panel title="Incident queue"><IssueList issues={issues.data??[]} open={setIncident}/></Panel>}
        {screen==='Quality & security' && <><div className="cards compact"><Metric icon={<BarChart3/>} label="Mean quality score" value={pct(summary?.quality??null)} detail="Reported evaluations"/><Metric icon={<Shield/>} label="Security incidents" value={integer(openIncidents.filter(i=>i.rule==='security').length)} detail="Open policy anomalies"/></div><Panel title="Quality and security incidents"><IssueList issues={(issues.data??[]).filter(i=>['quality','security'].includes(i.rule))} open={setIncident}/></Panel><EventTable title="Instrumented metrics" query={'events?kind=metric&'+params} open={setTrace}/></>}
        {screen==='Data sources' && <><Panel title="Telemetry drivers"><div className="driver-grid">{drivers.data?.map(d=><div key={d.id}><Database size={19}/><strong>{driverNames[d.id]??d.id}</strong><span className="pill">{d.status}</span><p>{d.capabilities.join(' · ')}</p><small>{integer(d.accepted)} accepted · {integer(d.failures)} errors</small></div>)}</div></Panel>{mock.data && <Simulator simulation={mock.data} mutate={mutate} pending={pending}/>}</>}
        {screen==='Audit log' && <AuditLog/>}
      </div>
    </main>
    {currentIncident && !trace && <Drawer title={currentIncident.title} close={()=>{setIncident('');setNotice('')}}><IncidentDetail key={incident} issue={currentIncident} notice={notice} pending={pending} mutate={mutate} openTrace={setTrace} codexEnabled={capabilities.data?.codex??false} validationEnabled={capabilities.data?.validation??false}/></Drawer>}
    {trace && <Drawer title="Distributed trace" close={()=>setTrace('')}><code className="trace-id">{trace}</code>{traceRows.error && <p role="alert">{traceRows.error.message}</p>}{traceRows.data?.length===0 && <p>No spans found.</p>}{traceRows.data?.map(row=><details className={'trace-span '+(row.parent_id?'child':'')} key={row.id}><summary><strong>{row.name}</strong><span>{row.kind} · {ms(row.latency_ms)}</span></summary><pre>{JSON.stringify(row,null,2)}</pre></details>)}</Drawer>}
    <DashboardChat open={chatOpen} close={()=>setChatOpen(false)} source={source} application={application} minutes={minutes}
      openAI={capabilities.data?.chat_openai??false} openIncident={id=>{setChatOpen(false);setScreen('Incidents');setIncident(id)}}/>
  </div>
}

function DashboardChat({open,close,source,application,minutes,openAI,openIncident}:{
  open:boolean; close:()=>void; source:string; application:string; minutes:number; openAI:boolean; openIncident:(id:string)=>void
}) {
  const [messages,setMessages] = useState<ChatMessage[]>([])
  const [input,setInput] = useState('')
  const [sending,setSending] = useState(false)
  const [error,setError] = useState('')
  const [useOpenAI,setUseOpenAI] = useState(false)

  async function ask(question:string) {
    if (!question.trim() || sending) return
    setSending(true)
    setError('')
    setInput('')
    setMessages(list=>[...list,{role:'user',content:question}])
    try {
      const result = await api<ChatAnswer>('chat',{
        question, source, application, minutes, use_openai:useOpenAI && openAI,
        history:messages.slice(-6).map(({role,content})=>({role,content:content.slice(0,2000)})),
      })
      setMessages(list=>[...list,{role:'assistant',content:result.answer,result}])
    } catch (err) {
      setError(err instanceof Error?err.message:'Could not fetch an answer.')
      setInput(question)
    } finally {
      setSending(false)
    }
  }

  if (!open) return null
  return <Drawer title="Ask Sentinel" close={close}>
    <p>Ask about telemetry and incidents in your current dashboard filters.</p>
    <div className="chat-options"><span className="pill">Last {minutes} min · {application||'All applications'} · {driverNames[source]||source||'All sources'}</span>
      {openAI && <label><input type="checkbox" checked={useOpenAI} onChange={e=>setUseOpenAI(e.target.checked)}/> Use OpenAI for this chat</label>}
      {openAI && useOpenAI && <small>Questions, recent chat and telemetry summaries are sent to OpenAI.</small>}
    </div>
    <div className="chat-suggestions">{['What incidents are open?','Why were requests unsuccessful?','Show application usage','Show stack traces'].map(question=>
      <button className="button secondary" type="button" disabled={sending} key={question} onClick={()=>void ask(question)}>{question}</button>)}</div>
    <div className="chat-transcript" role="log" aria-label="Chat transcript">{messages.map((message,index)=>
      <article key={index} className={'chat-message '+message.role}>
        <small>{message.role==='user'?'You':message.result.mode==='openai'?'Sentinel · OpenAI':'Sentinel · Local'}</small>
        <p>{message.content}</p>
        {message.role==='assistant' && <><small>{message.result.scope}</small>{message.result.notice&&<small>{message.result.notice}</small>}
          {message.result.incidents.map(issue=><button key={issue.id} className="text-button chat-reference" onClick={()=>openIncident(issue.id)}>{issue.title} · {issue.application}</button>)}</>}
      </article>)}{sending && <p>Checking telemetry…</p>}</div>
    {error && <p className="notice" role="alert">{error}</p>}
    <form className="chat-form" onSubmit={event=>{event.preventDefault();void ask(input.trim())}}>
      <label htmlFor="chat-question">Your question</label>
      <div><input id="chat-question" value={input} onChange={event=>setInput(event.target.value)} maxLength={1500} placeholder="Ask about incidents, latency, cost…" autoFocus/>
      <button className="button primary" disabled={sending||!input.trim()}><Send size={16}/> Send</button></div>
    </form>
  </Drawer>
}

function Select({value,change,options}:{value:string;change:(v:string)=>void;options:[string,string][]}) {
  return <span className="select"><select value={value} onChange={e=>change(e.target.value)}>{options.map(([v,label])=><option value={v} key={v}>{label}</option>)}</select><ChevronDown size={14}/></span>
}
function Panel({title,description,action,children}:{title:string;description?:string;action?:ReactNode;children:ReactNode}) {
  return <section className="panel"><div className="panel-heading"><div><h2>{title}</h2>{description && <p>{description}</p>}</div>{action}</div>{children}</section>
}
function Metric({icon,label,value,detail}:{icon:ReactNode;label:string;value:string;detail:string}) {
  return <div className="metric"><div><span>{label}</span><i>{icon}</i></div><strong>{value}</strong><small>{detail}</small></div>
}
function Traffic({data}:{data?:Overview}) {
  return <div className="chart"><ResponsiveContainer width="100%" height="100%"><AreaChart data={data?.series??[]} margin={{left:0,right:10,top:12,bottom:0}}>
    <defs><linearGradient id="traffic" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#c8f477" stopOpacity={.28}/><stop offset="100%" stopColor="#c8f477" stopOpacity={.015}/></linearGradient></defs>
    <CartesianGrid vertical={false} stroke="#282d30" strokeDasharray="3 4"/><XAxis dataKey="time" tickFormatter={timeLabel} tick={{fill:'#a0a7a6',fontSize:12}} tickLine={false} axisLine={false} minTickGap={28}/><YAxis width={39} tick={{fill:'#a0a7a6',fontSize:12}} tickLine={false} axisLine={false} allowDecimals={false}/>
    <Tooltip labelFormatter={value=>timeLabel(Number(value))} contentStyle={{background:'#222728',border:'1px solid #424949',borderRadius:8}}/>
    <Area type="monotone" dataKey="requests" name="Requests" stroke="#c8f477" strokeWidth={2} fill="url(#traffic)" isAnimationActive={false}/><Area type="monotone" dataKey="errors" name="Unsuccessful" stroke="#f29a83" strokeWidth={1.5} fill="transparent" isAnimationActive={false}/>
  </AreaChart></ResponsiveContainer></div>
}
function GroupTable({rows,onPick}:{rows?:Group[];onPick?:(name:string)=>void}) {
  return <div className="table-wrap"><table><thead><tr>{['Name','Hits','Successful','Failed','Failure reasons','Compute FLOPs','P95 latency','Error rate','Tokens','Est. cost','Cost / priced request','Quality'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{rows?.map(r=><tr key={r.name}>
    <td>{onPick?<button className="text-button" onClick={()=>onPick(r.name)}>{r.name}</button>:r.name}</td>
    <td>{integer(r.requests)}</td><td>{integer(r.requests-r.errors)}</td><td>{integer(r.errors)}</td>
    <td>{r.errors?<details><summary>{Object.keys(r.failure_reasons??{}).length} reported reasons</summary>
      {Object.entries(r.failure_reasons??{}).map(([reason,count])=><small key={reason}>{reason.replaceAll('_',' ')} · {integer(count)}</small>)}</details>:'—'}</td>
    <td>{r.compute_flops!=null?<>{BigInt(r.compute_flops).toLocaleString()}<small>{integer(r.compute_samples)} of {integer(r.requests)} hits reported</small></>:'—'}</td>
    <td>{ms(r.p95_ms)}</td><td>{pct(r.error_rate)}</td><td>{integer(r.tokens)}<small>{integer(r.cached_tokens)} cached</small></td>
    <td>{currency(r.cost_usd)}</td><td>{currency(r.cost_usd===null||!r.cost_samples?null:r.cost_usd/r.cost_samples)}</td><td>{pct(r.quality)}</td>
  </tr>)}{!rows?.length && <tr><td colSpan={12}>No matching requests.</td></tr>}</tbody></table></div>
}
function EventTable({query,title='Recent telemetry',open}:{query:string;title?:string;open:(id:string)=>void}) {
  const rows = useData<EventRow[]>(query)
  return <Panel title={title}><div className="table-wrap"><table><thead><tr>{['Time','Operation','Application','Source','Status','Failure details','Measurement'].map(h=><th key={h}>{h}</th>)}</tr></thead><tbody>{rows.data?.map(r=><tr key={r.id}><td>{new Date(r.timestamp).toLocaleTimeString()}</td><td>{r.trace_id?<button className="text-button" onClick={()=>open(r.trace_id!)}>{r.name}</button>:r.name}</td><td>{r.application}<small>{r.environment} · {r.model}</small></td><td>{r.simulated?'Simulated':driverNames[r.source]??r.source}</td><td><span className={'pill '+(r.status==='ok'?'':'warn')}>{r.status}</span></td>
    <td>{r.status==='ok'?'—':<><strong>{r.error_type?.replaceAll('_',' ')||'Reason unavailable'}</strong><small>{r.retries??0} retries</small>{r.stack_trace?<details><summary>{r.simulated?'Simulated stack trace':'Stack trace'}</summary><pre>{r.stack_trace}</pre></details>:<small>Stack trace unavailable</small>}</>}</td>
    <td>{r.kind==='metric'?r.metric_value+' '+(r.metric_unit??''):ms(r.latency_ms)}</td></tr>)}
    {!rows.data?.length && <tr><td colSpan={7}>{rows.error?.message??(rows.isPending?'Loading…':'No matching telemetry.')}</td></tr>}</tbody></table></div></Panel>
}
function IssueList({issues,open}:{issues:Incident[];open:(id:string)=>void}) {
  return issues.length?<ul className="issue-list">{issues.map(i=><li key={i.id}><button onClick={()=>open(i.id)}><AlertTriangle size={17}/><span><strong>{i.title}</strong><small>{i.application} · {driverNames[i.source]??i.source}</small></span><span className={'pill '+(i.stage==='verified'?'':'warn')}>{i.stage}</span></button></li>)}</ul>:<p className="empty">No matching incidents.</p>
}
function Drawer({title,close,children}:{title:string;close:()=>void;children:ReactNode}) {
  useEffect(()=>{
    function keydown(event:KeyboardEvent) { if(event.key==='Escape') close() }
    window.addEventListener('keydown',keydown)
    return ()=>window.removeEventListener('keydown',keydown)
  },[close])
  return <div className="scrim" onClick={close}><section className="drawer" role="dialog" aria-label={title} aria-modal="true" onClick={e=>e.stopPropagation()}><header><h2>{title}</h2><button aria-label="Close" className="icon-button" onClick={close}><X size={20}/></button></header>{children}</section></div>
}
type Mutate = (path:string,body:object,method?:string)=>Promise<void>
function IncidentDetail({issue,notice,pending,mutate,openTrace,codexEnabled,validationEnabled}:{issue:Incident;notice:string;pending:boolean;mutate:Mutate;openTrace:(id:string)=>void;codexEnabled:boolean;validationEnabled:boolean}) {
  const [note,setNote] = useState('')
  const stage = steps.findIndex(s=>s.toLowerCase()===issue.stage)
  const needsNote = issue.source!=='mock' && (stage===1||stage===2)
  const signal = (v:number|null) => issue.rule==='latency'?ms(v):issue.rule==='cost'?currency(v):pct(v)
  return <><p>{issue.application} · {issue.environment} · {driverNames[issue.source]??issue.source}</p>
    <ol className="steps">{steps.map((s,i)=><li className={i<=stage?'complete':''} key={s}>{s}</li>)}</ol>
    <dl className="evidence"><dt>Observed</dt><dd>{signal(issue.observed)}</dd><dt>Baseline</dt><dd>{signal(issue.baseline)}</dd><dt>Window samples</dt><dd>{issue.samples} recent · {issue.baseline_samples} historical</dd><dt>Opened</dt><dd>{datetime(issue.opened)}</dd></dl>
    {Object.keys(issue.models).length>0 && <details><summary>Model, error and prompt evidence</summary><pre>{JSON.stringify({models:issue.models,errors:issue.errors,prompt_versions:issue.prompt_versions},null,2)}</pre></details>}
    {issue.trace_ids.length>0 && <details><summary>Related traces</summary><ul>{issue.trace_ids.map(t=><li key={t}><button className="text-button" onClick={()=>openTrace(t)}>{t}</button></li>)}</ul></details>}
    {issue.diagnosis && <div className="detail"><h3>Investigation</h3><p>{issue.diagnosis}</p></div>}
    {issue.proposal && <div className="detail"><h3>Proposed remediation</h3><p>{issue.proposal}</p></div>}
    {issue.test && <div className="detail"><h3>Validation evidence</h3><pre>{JSON.stringify(issue.test,null,2)}</pre></div>}
    {issue.verification && <div className="detail"><h3>Recovery evidence</h3><pre>{JSON.stringify(issue.verification,null,2)}</pre></div>}
    {notice && <p role="alert" className="notice">{notice}</p>}
    {stage<5 && <form className="form" onSubmit={async e=>{e.preventDefault();await mutate('incidents/'+issue.id,{action:stageActions[stage],note})}}>
      {needsNote && <label>{stage===1?'Proposed fix or patch reference':'External validation results'}<textarea required value={note} onChange={e=>setNote(e.target.value)} maxLength={12000} key={stage}/></label>}
      <div className="button-row"><button className="button primary" disabled={pending}>{actionLabels[stage]}</button>
      {codexEnabled && issue.source!=='mock' && stage<2 && <button type="button" className="button secondary" disabled={pending} onClick={()=>void mutate('incidents/'+issue.id,{action:stageActions[stage],use_codex:true})}>{stage===0?'Investigate with Codex':'Ask Codex for a patch'}</button>}
      {validationEnabled && issue.source!=='mock' && stage===2 && <button type="button" className="button secondary" disabled={pending} onClick={()=>void mutate('incidents/'+issue.id,{action:'test',run_validation:true})}>Run configured tests</button>}</div></form>}</>
}
function Simulator({simulation,mutate,pending}:{simulation:Simulation;mutate:Mutate;pending:boolean}) {
  function submitConfig(e:FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const fields = new FormData(e.currentTarget)
    void mutate('simulation',Object.fromEntries(Array.from(fields,([key,value])=>[key,Number(value)])),'PUT')
  }
  const control = simulation.status==='running'?'pause':simulation.status==='paused'?'resume':'start'
  return <Panel title="Simulation controls" description="Generated events are labeled as simulated and use the shared ingestion pipeline.">
    <div className="simulation-controls"><div className="button-row"><button className="button primary" disabled={pending} onClick={()=>void mutate('simulation/control',{action:control})}>{control==='pause'?<Pause size={16}/>:<Play size={16}/>} {control}</button><button className="button secondary" disabled={pending||simulation.status==='stopped'} onClick={()=>void mutate('simulation/control',{action:'stop'})}><Square size={15}/> Stop</button></div>
    <form className="form form-grid" onSubmit={submitConfig} key={JSON.stringify(simulation.config)}>{([['rate','Requests per tick',1,50,1],['latency_ms','Median latency (ms)',10,30000,1],['seed','Random seed',undefined,undefined,1],['speed','Simulation speed',.25,5,.25]] as const).map(([name,label,min,max,step])=><label key={name}>{label}<input required type="number" name={name} defaultValue={simulation.config[name]} min={min} max={max} step={step}/></label>)}<button className="button secondary" disabled={pending}>Save configuration</button></form>
    <form className="form form-grid" onSubmit={e=>{e.preventDefault();const values=new FormData(e.currentTarget);void mutate('simulation/fault',{application:values.get('application'),fault:values.get('fault'),seconds:Number(values.get('seconds'))})}}>
      <label>Application<select name="application">{simulation.applications.map(a=><option key={a}>{a}</option>)}</select></label><label>Scenario<select name="fault">{simulation.scenarios.map(a=><option key={a}>{a}</option>)}</select></label><label>Duration (seconds)<input required name="seconds" type="number" min="20" max="900" defaultValue="120"/></label><button className="button secondary" disabled={pending||simulation.status!=='running'}>Inject incident</button>
    </form>
    {simulation.faults.map(f=><p key={f.application+f.fault}>{f.application} · {f.fault} until {datetime(f.until)}</p>)}
    <form className="form form-grid" onSubmit={e=>{e.preventDefault();void mutate('simulation/backfill',{minutes:Number(new FormData(e.currentTarget).get('minutes'))})}}><label>History (minutes)<input required type="number" name="minutes" min="1" max="120" defaultValue="30"/></label><button className="button secondary" disabled={pending}>Generate history</button></form></div>
  </Panel>
}
function AuditLog() {
  const records = useData<Audit[]>('audit')
  return <Panel title="Recent audit events"><div className="table-wrap"><table><thead><tr><th>Time</th><th>Action</th><th>Incident</th><th>Evidence</th></tr></thead><tbody>{records.data?.map((r,i)=><tr key={r.time+'-'+i}><td>{datetime(r.time)}</td><td>{r.action}</td><td><code>{r.incident_id}</code></td><td><details><summary>View evidence</summary><pre>{JSON.stringify(r.detail,null,2)}</pre></details></td></tr>)}{!records.data?.length&&<tr><td colSpan={4}>{records.error?.message??'No audit events yet.'}</td></tr>}</tbody></table></div></Panel>
}

createRoot(document.getElementById('root')!).render(<QueryClientProvider client={client}><App/></QueryClientProvider>)
