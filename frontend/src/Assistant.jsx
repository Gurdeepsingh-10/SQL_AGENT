import React,{useEffect,useRef,useState} from 'react';
import {Sparkles,Send,Settings2,Plus,Database,ShieldCheck,Download,BarChart3} from 'lucide-react';
import Providers from './Providers.jsx';
import {ResultChart} from './Analytics.jsx';

const modeLabels={server:'Shared AI',personal:'My AI key',local:'Local AI'};
const actionLabels={Insert:'Add records',Update:'Update records',Delete:'Delete records',Create:'Create database object',Drop:'Remove database object',Alter:'Change database structure',TruncateTable:'Empty table',Transaction:'Apply transaction'};

function ChangeReview({active,turn,api,post,onChanged,onSettings}) {
  const [preview,setPreview]=useState(null),[ack,setAck]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[done,setDone]=useState(false);
  const base='/mutations/'+active;
  useEffect(()=>{if(!preview)return;const timer=setTimeout(()=>{setPreview(null);setAck(false);setError('Review expired. Prepare the change again.')},preview.expires_in*1000);return()=>clearTimeout(timer)},[preview]);
  async function prepare(){setBusy(true);setError('');try{
    const status=await api(base+'/status');
    if(!status.enabled)throw Error('Database changes are disabled by the administrator. No data was modified.');
    if(!status.configured)throw Error('Set up database change permissions first. No data was modified.');
    setPreview(await post(base+'/preview',{sql:turn.generated_sql}));setAck(false);
  }catch(e){setError(e.message)}finally{setBusy(false)}}
  async function apply(){setBusy(true);setError('');try{const data=await post(base+'/execute',{token:preview.token});setDone(data);setPreview(null);onChanged()}catch(e){setPreview(null);setAck(false);setError(e.message)}finally{setBusy(false)}}
  return <div className="change-review">
    <strong><ShieldCheck size={17}/> Database change {done?'completed':'proposed'}</strong>
    {done?<p role="status">Committed successfully{done.affected_rows?': '+done.affected_rows+' rows affected':''}. Your database has changed.</p>:<>
      <p>Nothing has changed yet. Review the planned action before allowing the agent to apply it.</p>
      {!preview?<button disabled={busy} onClick={prepare}>Review proposed change</button>:<>
        <h3>{actionLabels[preview.kind]||preview.kind}</h3><p>{preview.warning}</p>
        <pre>{preview.sql}</pre>
        <label className="consent"><input type="checkbox" checked={ack} onChange={e=>setAck(e.target.checked)}/> I approve this exact change to this database.</label>
        <div className="analytics-actions"><button className="danger-button" onClick={apply} disabled={!ack||busy}>Apply database change</button><button disabled={busy} onClick={()=>{setPreview(null);setAck(false)}}>Cancel</button></div>
      </>}
      {error&&<div role="alert" className="notice error">{error} <button onClick={onSettings}>Change permissions</button></div>}
    </>}
  </div>
}

export default function Assistant({active,current,schema,api,post,DataTable,exportCsv,mode,onMode,onOpenEditor,onAnalyze,onWrites,onChanged,prefill,onPrefillConsumed,onConnect}){
  const [turns,setTurns]=useState([]),[prompt,setPrompt]=useState(prefill||''),[consent,setConsent]=useState(false),[busy,setBusy]=useState(false),[loading,setLoading]=useState(!!active),[error,setError]=useState(''),[status,setStatus]=useState(null),[settingsOpen,setSettingsOpen]=useState(false);
  const [chartOpen,setChartOpen]=useState({}),[pending,setPending]=useState(null);
  const transcript=useRef(null);
  const live=useRef(true);
  const path='/agent/conversations/'+active;
  useEffect(()=>{live.current=true;if(active)api(path).then(r=>{if(live.current)setTurns(r)}).catch(e=>{if(live.current)setError(e.message)}).finally(()=>{if(live.current)setLoading(false)});return()=>{live.current=false}},[active]);
  useEffect(()=>{if(prefill){setPrompt(prefill);onPrefillConsumed()}},[prefill]);
  useEffect(()=>{if((turns.length||pending)&&transcript.current)transcript.current.scrollTop=transcript.current.scrollHeight},[turns,pending]);
  useEffect(()=>{if(status&&mode==='server'&&!status.server){if(Object.keys(status.personal).some(p=>status.personal[p]&&status.models[p]&&!status.models[p].startsWith('REPLACE_')))onMode('personal');else if(status.local)onMode('local')}},[status,mode]);
  const ready=status&&(mode==='server'?status.server:mode==='local'?status.local:Object.keys(status.personal).some(p=>status.personal[p]&&status.models[p]&&!status.models[p].startsWith('REPLACE_')));
  const firstTable=schema?.tables?.[0]?.name;
  const examples=['What data is available in this database?',firstTable?'Show me the first 10 records in '+firstTable:'Show me a summary of my data','Find missing values in my data','Help me add a new record'];
  async function send(e){e.preventDefault();const question=prompt.trim();if(!question||!ready||!active||!consent||busy||loading)return;
    setBusy(true);setError('');setPrompt('');setPending(question);
    try{
      const answer=await post('/agent/query',{query:question,connection_id:active,allow_external_ai:true,provider_mode:mode});
      if(live.current)setTurns(prev=>[...prev,{...answer,question,id:'live-'+Date.now(),live:true}]);
    }catch(err){if(live.current){setError(err.message);setPrompt(question)}}finally{if(live.current){setBusy(false);setPending(null)}}
  }
  async function reset(){if(!active||busy||loading||!confirm('Start a fresh conversation for '+current?.connection_name+'? Existing conversation messages will be cleared.'))return;setBusy(true);try{await api(path,{method:'DELETE'});setTurns([]);setError('')}catch(e){setError(e.message)}finally{setBusy(false)}}
  return <section className="assistant-workspace">
    <div className="assistant-top"><div><span className="assistant-badge"><Sparkles size={17}/> database assistant</span><h2>{current?.connection_name||'your database'}</h2><p>Ask questions, explore your data, and request changes in everyday language.</p></div><div className="assistant-tools"><button disabled={!active||busy||loading} onClick={reset}><Plus size={16}/> New chat</button><button onClick={()=>setSettingsOpen(v=>!v)} aria-expanded={settingsOpen}><Settings2 size={16}/> AI settings</button></div></div>
    {status&&!ready&&!settingsOpen&&<div className="provider-reminder notice"><Sparkles size={18}/><div><strong>Connect an AI model to start chatting.</strong><p>Use a shared model or add your own key once.</p></div><button onClick={()=>{onMode('personal');setConsent(false);setSettingsOpen(true)}}>Add my API key</button></div>}
    <div className={settingsOpen?'provider-onboarding':'provider-onboarding provider-collapsed'}>
      <Providers api={api} mode={mode} onMode={value=>{onMode(value);setConsent(false)}} onStatus={setStatus}/>
    </div>
    {!active?<div className="assistant-welcome"><Database size={44}/><h3>Connect a database to begin.</h3><p>Each database gets its own separate conversation.</p><button className="primary" onClick={onConnect}>Connect database</button></div>:<>
      <div className="chat-transcript" ref={transcript} aria-live="polite">
        {loading?<div className="skeleton-group" aria-label="Loading conversation"><div/><div/><div/></div>:!turns.length&&!pending?<div className="assistant-welcome"><Sparkles size={43}/><h3>What can I help you do?</h3><p>No SQL knowledge needed. Start with an idea, then ask follow-up questions.</p><div className="suggestion-grid">{examples.map(x=><button key={x} onClick={()=>setPrompt(x)}>{x}</button>)}</div></div>:turns.map((turn,i)=><article className="chat-turn" key={turn.id??i}><div className="chat-user"><span>you</span><p>{turn.question}</p></div><div className="chat-agent"><div className="agent-label"><Sparkles size={16}/> sql agent {turn.execution_time!=null&&<small>{turn.execution_time.toFixed(1)} s</small>}</div><p className="agent-message">{turn.message}</p>
        {turn.results?.length>0&&<><div className="chat-result-tools"><strong>{turn.result_count} rows returned</strong><button onClick={()=>onAnalyze(turn.generated_sql,turn.question)}>Analyze results</button><button onClick={()=>exportCsv(turn.results,Object.keys(turn.results[0]))}><Download size={14}/> CSV</button>{turn.chart_config?.kind!=='table'&&turn.chart_config?.kind&&<button onClick={()=>setChartOpen(v=>({...v,[turn.id]:!v[turn.id]}))}><BarChart3 size={14}/> {chartOpen[turn.id]?'Table':'Chart'}</button>}</div>{chartOpen[turn.id]?<ResultChart result={{data:turn.results}} chart={turn.chart_config}/>:<DataTable rows={turn.results}/>}</>}
        {turn.requires_confirmation&&turn.live&&<ChangeReview active={active} turn={turn} api={api} post={post} onChanged={onChanged} onSettings={onWrites}/>}
        {turn.requires_confirmation&&!turn.live&&<p className="muted">Historical proposal. Ask again if you want to prepare a new change.</p>}
        {turn.generated_sql&&<details className="sql-details"><summary>View generated SQL (optional)</summary><pre>{turn.generated_sql}</pre><button onClick={()=>onOpenEditor(turn.generated_sql)}>Open advanced editor</button></details>}
        {!turn.live&&turn.result_count>0&&<small className="muted">Previous result rows aren't stored. Ask again to retrieve current data.</small>}
        </div></article>)}
        {pending&&<article className="chat-turn"><div className="chat-user"><span>you</span><p>{pending}</p></div><div className="chat-agent thinking"><Sparkles size={16}/> Working with your database…</div></article>}
      </div>
      {error&&<div className="notice error" role="alert">{error}</div>}
      <form className="chat-composer" onSubmit={send}><label htmlFor="assistant-prompt">Ask anything about this database</label><div className="prompt-wrap"><textarea id="assistant-prompt" value={prompt} onChange={e=>setPrompt(e.target.value)} placeholder="e.g. Show total sales by month, then compare with last year…" maxLength={1000} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send(e)}}}/><button className="primary" aria-label="Send message" disabled={!ready||!consent||!prompt.trim()||busy||loading}><Send size={18}/> Send</button></div>
      <label className="consent"><input type="checkbox" checked={consent} onChange={e=>setConsent(e.target.checked)}/> Allow {modeLabels[mode]} to process my question, recent conversation, schema and business definitions. Do not enter secrets.</label><small className="muted">Enter to send · Shift+Enter for a new line · Changes always need approval.</small></form>
    </>}
  </section>
}
