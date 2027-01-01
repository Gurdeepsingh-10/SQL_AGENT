import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import CodeMirror from '@uiw/react-codemirror';
import { sql, PostgreSQL, SQLite, MySQL } from '@codemirror/lang-sql';
import { oneDark } from '@codemirror/theme-one-dark';
import { Database, PanelLeft, Terminal, Play, Table2, ChevronDown, ChevronRight, Plus, RefreshCw, Save, History, Download, GitBranch, Sparkles, LogOut, Search, ShieldCheck, CircleAlert, Check, X, Server, Network, FileText, BookOpen, ArrowUpRight } from 'lucide-react';
import '@fontsource/chakra-petch/400.css';
import '@fontsource/chakra-petch/500.css';
import '@fontsource/chakra-petch/600.css';
import '@fontsource/chakra-petch/700.css';
import '@fontsource/space-mono/400.css';
import '@fontsource/space-mono/700.css';
import './style.css';
import './legacy-theme.css';
import Assistant from './Assistant.jsx';
import Overview from './Overview.jsx';
import Analytics, {RelationshipGraph, ResultChart} from './Analytics.jsx';
import {BarChart3,ShieldAlert,Users,Clock,Activity,Sun,Moon,Settings2} from 'lucide-react';
import Writes from './Writes.jsx';
import Providers from './Providers.jsx';
import Rooms from './Rooms.jsx';
import Settings from './Settings.jsx';
import Jobs from './Jobs.jsx';

// The React workspace uses server-side HttpOnly cookies. Bearer tokens are
// only retained by the legacy API, not read or persisted by this application.
sessionStorage.removeItem('sql_agent_token');
localStorage.removeItem('sql_agent_token');
const csrfToken=()=>document.cookie.split('; ').find(c=>c.startsWith('sql_agent_csrf='))?.split('=')[1]||'';
async function api(path, options = {}) {
  const controller = new AbortController();
  const timeout = setTimeout(()=>controller.abort(),path.startsWith('/agent/')?180000:45000);
  let response;
  try { response = await fetch(path, {
    credentials:'same-origin', signal:controller.signal,
    ...options,
    headers: { ...(options.body ? {'Content-Type': 'application/json'} : {}), 'X-CSRF-Token':csrfToken(), ...options.headers },
  }); } catch(e) { if(e.name==='AbortError') throw new Error('Request timed out. Check the outcome before retrying any change.'); throw e; } finally {clearTimeout(timeout)}
  if (response.status === 204) return null;
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    if (response.status === 401 && path !== '/auth/session/login') window.dispatchEvent(new Event('sessionexpired'));
    const message = typeof payload.detail === 'string' ? payload.detail : 'Request failed (' + response.status + ').';
    throw new Error(message);
  }
  return payload;
}
const json = body => JSON.stringify(body);
const post = (path, body) => api(path, { method:'POST', body:json(body) });
const IconButton = ({icon: Icon, children, ...props}) => <button {...props}><Icon size={15}/>{children}</button>;
const quoteIdentifier=(value,dialect)=>{const mark=dialect==='mysql'?'`':'"';return mark+value.replaceAll(mark,mark+mark)+mark};
const formatTime = seconds => seconds === undefined ? '—' : `${Math.round(seconds * 1000)} ms`;

function Brand() {
  return <div className="brand"><Database size={28}/><strong>sql agent</strong></div>;
}

function Auth({onAuth}) {
  const [register, setRegister] = useState(false);
  const [form, setForm] = useState({email:'', username:'', password:''});
  const [busy,setBusy] = useState(false);
  const [error,setError] = useState('');
  const [providers,setProviders] = useState({});
  useEffect(()=>{api('/auth/providers').then(setProviders).catch(()=>{})},[]);
  const change = key => e => setForm({...form,[key]:e.target.value});
  async function submit(e) {
    e.preventDefault(); setBusy(true); setError('');
    try {
      if (register) await post('/auth/register', form);
      const result=await post('/auth/session/login', {email:form.email,password:form.password});
      // Verify the browser accepted the session cookie before showing the workspace.
      onAuth(await api('/auth/me'));
    } catch(e) {setError(e.message)} finally {setBusy(false)}
  }
  return <main className="login-page">
    <div className="login-side"><Brand/><div className="login-intro"><div className="eyebrow"><span className="status-dot"/> A workspace for your data</div><h1>Talk to your<br/>database.<br/><span>No SQL required.</span></h1><p>Ask questions, explore your data, and make approved changes in everyday language.</p><div className="login-code"><div><i/><i/><i/><span>playground</span></div><pre><span>you:</span> How many employees are in each department?<br/><br/><span>sql agent:</span> I can show you a breakdown and a chart.</pre></div></div><div className="login-foot"><ShieldCheck size={16}/> Read-only execution by default</div></div>
    <section className="login-form"><div className="login-card"><div className="mobile-brand"><Brand/></div><h2>{register?'Create your account':'Welcome back'}</h2><p>{register?'Start exploring your databases.':'Sign in to your SQL workspace.'}</p><form onSubmit={submit}>
      {register && <label>Username<input autoComplete="username" value={form.username} onChange={change('username')} required minLength={3} placeholder="yourname"/></label>}
      <label>Email<input type="email" autoComplete="email" value={form.email} onChange={change('email')} required placeholder="you@example.com"/></label>
      <label>Password<input type="password" autoComplete={register?'new-password':'current-password'} value={form.password} onChange={change('password')} required minLength={register?8:1} placeholder="Enter password"/></label>
      {error && <div className="notice error"><CircleAlert size={15}/>{error}</div>}
      <button className="primary login-submit" disabled={busy}>{busy?'Please wait…':register?'Create account':'Sign in'} <ArrowUpRight size={15}/></button>
    </form>{(providers.google||providers.github)&&<div className="oauth-actions"><div className="oauth-divider"><span/>or<span/></div>{providers.google&&<button onClick={()=>window.location.assign('/auth/google/login')}>Continue with Google</button>}{providers.github&&<button onClick={()=>window.location.assign('/auth/github/login')}>Continue with GitHub</button>}</div>}<p className="switch-auth">{register?'Already have an account?':'New to SQL Agent?'} <button className="text-button" onClick={()=>{setRegister(!register);setError('')}}>{register?'Sign in':'Create account'}</button></p></div></section>
  </main>;
}

function ConnectDialog({onClose,onCreated}) {
  const [name,setName]=useState(''); const [url,setUrl]=useState('');
  const [busy,setBusy]=useState(false);const [message,setMessage]=useState('');const [success,setSuccess]=useState(false);
  async function submit(e, test=false) {
    e.preventDefault();setBusy(true);setMessage('');setSuccess(false);
    try {
      if (test) {await post('/connections/test',{connection_url:url});setSuccess(true);setMessage('Connection and TLS validation succeeded.')}
      else {const created=await post('/connections/add',{connection_name:name,connection_url:url});onCreated(created);onClose()}
    } catch(e) {setMessage(e.message)} finally {setBusy(false)}
  }
  return <div className="overlay" onClick={onClose}><section role="dialog" aria-modal="true" aria-labelledby="connect-title" className="dialog" onClick={e=>e.stopPropagation()}><div className="dialog-head"><div><h2 id="connect-title">Add database</h2><p>Use database credentials with read-only privileges.</p></div><IconButton icon={X} className="icon-button" aria-label="Close" onClick={onClose}/></div><form onSubmit={submit}>
    <label>Connection name<input value={name} onChange={e=>setName(e.target.value)} placeholder="Production analytics" required/></label>
    <label>Connection URL<input type="password" autoComplete="off" value={url} onChange={e=>setUrl(e.target.value)} required placeholder="postgresql://user:password@host/db"/></label>
    <div className="notice"><ShieldCheck size={16}/> Credentials are encrypted. Remote PostgreSQL and enabled MySQL use verified TLS; local SQLite and DuckDB require operator opt-in.</div>
    {message && <div className={'notice '+(success?'success':'error')}>{success?<Check size={16}/>:<CircleAlert size={16}/>} {message}</div>}
    <div className="dialog-actions"><button type="button" onClick={e=>submit(e,true)} disabled={busy||!url}>Test</button><button className="primary" disabled={busy||!name||!url}>{busy?'Connecting…':'Save connection'}</button></div>
  </form></section></div>
}

const TablePreferences=React.createContext(25);
function DataTable({rows=[],columns}) {
  const preferred=React.useContext(TablePreferences);
  const [page,setPage]=useState(0),[size,setSize]=useState(preferred);
  useEffect(()=>{setSize(preferred);setPage(0)},[preferred]);
  useEffect(()=>setPage(0),[rows]);
  const pages=Math.max(1,Math.ceil(rows.length/size)), current=Math.min(page,pages-1);
  const keys=columns?.length?columns:Object.keys(rows[0]||{});
  if (!keys.length) return <div className="empty"><Table2 size={26}/><h3>No results yet</h3><p>Execute a query to see your results here.</p></div>;
  return <><div className="table-scroll"><table><thead><tr><th className="row-num">#</th>{keys.map(k=><th key={k}>{k}</th>)}</tr></thead><tbody>
    {rows.slice(current*size,(current+1)*size).map((row,i)=><tr key={current*size+i}><td className="row-num">{current*size+i+1}</td>{keys.map(k=><td key={k} title={row[k]===null?'NULL':String(row[k])}>{row[k]===null?<em>NULL</em>:typeof row[k]==='object'?JSON.stringify(row[k]):String(row[k]??'')}</td>)}</tr>)}
  </tbody></table>{!rows.length && <p className="table-empty">Query completed without matching rows.</p>}</div>{rows.length>0&&<div className="table-pagination"><span>{current*size+1}–{Math.min(rows.length,(current+1)*size)} of {rows.length} returned rows</span><label>Rows <select aria-label="Rows per page" value={size} onChange={e=>{setSize(Number(e.target.value));setPage(0)}}>{[10,25,50,100].map(n=><option key={n}>{n}</option>)}</select></label><button disabled={!current} onClick={()=>setPage(current-1)}>Previous</button><button disabled={current+1>=pages} onClick={()=>setPage(current+1)}>Next</button></div>}</>;
}

function exportCsv(rows, columns) {
  const safe = value => {
    let text = value === null || value === undefined ? '' : typeof value==='object'?JSON.stringify(value):String(value);
    if (typeof value === 'string' && /^[\s]*[=+@\-\t\r]/.test(text)) text = "'" + text;
    return '"' + text.replaceAll('"','""') + '"';
  };
  const content=[columns.map(safe).join(','),...rows.map(r=>columns.map(k=>safe(r[k])).join(','))].join('\r\n');
  const url=URL.createObjectURL(new Blob([content], {type:'text/csv;charset=utf-8'}));
  const a=document.createElement('a');a.href=url;a.download='sql-agent-results.csv';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function Workspace({user,onLogout}) {
  const [providerMode,setProviderMode]=useState('server'),[profile,setProfile]=useState(null);
  const displayName=profile?.display_name||profile?.username||user.username;
  const [connections,setConnections]=useState([]), [active,setActive]=useState(null), [connectOpen,setConnectOpen]=useState(false);
  const [schema,setSchema]=useState(null),[schemaLoading,setSchemaLoading]=useState(false),[search,setSearch]=useState(''),[expanded,setExpanded]=useState({});
  const [sqlText,setSqlText]=useState('SELECT 1 AS result;'),[result,setResult]=useState(null),[plan,setPlan]=useState(null);
  const [busy,setBusy]=useState(false),[error,setError]=useState(''),[tab,setTab]=useState('Results'),[view,setView]=useState(()=>location.hash.startsWith('#room-invite=')?'rooms':'copilot');
  const [history,setHistory]=useState([]),[saved,setSaved]=useState([]),[selectedSaved,setSelectedSaved]=useState(null),[saveName,setSaveName]=useState(''),[saveOpen,setSaveOpen]=useState(false);
  const [versions,setVersions]=useState([]),[sidebar,setSidebar]=useState(window.innerWidth > 650);
  const [prefill,setPrefill]=useState('');
  const [analysisQuery,setAnalysisQuery]=useState(null);
  const [theme,setTheme]=useState(()=>localStorage.getItem('sql-agent-theme')||'light');
  useEffect(()=>{document.documentElement.dataset.theme=theme;localStorage.setItem('sql-agent-theme',theme)},[theme]);
  const [debouncedSearch,setDebouncedSearch]=useState('');
  useEffect(()=>{const timer=setTimeout(()=>setDebouncedSearch(search),200);return()=>clearTimeout(timer)},[search]);
  function updateProfile(p){setProfile(p);setTheme(p.theme);setProviderMode(p.provider_mode)}
  useEffect(()=>{api('/settings/profile').then(updateProfile).catch(()=>{})},[]);
  const askAbout=message=>{setPrefill(message);setView('copilot')};
  const activeRef=useRef(active);activeRef.current=active;
  const pendingReview=useRef(null);
  function reviewRoomChange(cid,query){if(cid===active){setSqlText(query);setView('writes')}else{pendingReview.current={cid,query};setActive(cid);setView('writes')}}
  const base=active?'/workspace/'+active:'';
  const current=connections.find(c=>c.id===active);
  async function loadConnections(preferred) {
    try {const list=await api('/connections/list');setConnections(list);setActive(prev=>list.some(c=>c.id===(preferred??prev)&&c.is_active)?(preferred??prev):(list.find(c=>c.is_default&&c.is_active)||list.find(c=>c.is_active))?.id??null)}
    catch(e){setError(e.message)}
  }
  useEffect(()=>{loadConnections()},[]);
  const catalogRequest=useRef(0);
  async function loadSchema(id,page=1,filter=debouncedSearch) {
    if (!id) return;const sequence=++catalogRequest.current;setSchemaLoading(true);
    try {const params=new URLSearchParams({page:String(page),q:filter});const data=await api('/workspace/'+id+'/schema?'+params);if(activeRef.current===id&&catalogRequest.current===sequence){setSchema(data);setExpanded({})}}
    catch(e){if(activeRef.current===id&&catalogRequest.current===sequence)setError(e.message)} finally {if(activeRef.current===id&&catalogRequest.current===sequence)setSchemaLoading(false)}
  }
  useEffect(()=>{if(active)loadSchema(active,1,debouncedSearch)},[active,debouncedSearch]);
  async function refreshLists(id) {
    try {const [h,s]=await Promise.all([api('/workspace/'+id+'/history'),api('/workspace/'+id+'/saved')]);if(activeRef.current===id){setHistory(h);setSaved(s)}}
    catch(e){if(activeRef.current===id)setError(e.message)}
  }
  useEffect(()=>{
    setSchema(null);setExpanded({});setResult(null);setPlan(null);setHistory([]);setSaved([]);setSelectedSaved(null);setVersions([]);setPrefill('');setAnalysisQuery(null);setSqlText('SELECT 1 AS result;');setError('');setTab('Results');
    if(active){refreshLists(active)}
    if(pendingReview.current?.cid===active){setSqlText(pendingReview.current.query);pendingReview.current=null}
  },[active]);
  const editorExtensions=useMemo(()=>[sql({dialect:schema?.dialect==='sqlite'?SQLite:schema?.dialect==='mysql'?MySQL:PostgreSQL,schema:Object.fromEntries((schema?.tables||[]).map(t=>[t.name,t.columns.map(c=>c.name)]))})],[schema]);
  async function execute(explain=false) {
    if (!active||!sqlText.trim()||busy) return;
    const id=active;setBusy(true);setError('');setTab(explain?'Plan':'Results');
    try {
      const data=await post(base+(explain?'/explain':'/query'),{sql:sqlText,max_rows:500});
      if(activeRef.current!==id)return;
      if(explain)setPlan(data);else {setResult(data);if(data.success)setAnalysisQuery({sql:sqlText,label:'Last editor result'});refreshLists(id)}
      if(!data.success)setError(data.message||data.error||'Query failed');
    }catch(e){if(activeRef.current===id)setError(e.message)}finally{setBusy(false)}
  }
  function openSaved(query) {setSelectedSaved(query);setSaveName(query.name);setSqlText(query.sql);setVersions([]);setView('editor')}
  async function persist(e) {
    e.preventDefault();if(!saveName.trim()||!active)return;
    try {
      const body={name:saveName,sql:sqlText};
      const data=selectedSaved?await api(base+'/saved/'+selectedSaved.id,{method:'PUT',body:json({...body,expected_version:selectedSaved.version})}):await post(base+'/saved',body);
      setSelectedSaved(data);setSaveOpen(false);refreshLists(active);setError('');
    }catch(e){setError(e.message)}
  }
  // Fetch after opening, rather than allowing openSaved to clear the new array.
  async function openVersions(query) {
    openSaved(query);setTab('Versions');
    try{setVersions(await api(base+'/saved/'+query.id+'/versions'))}catch(e){setError(e.message)}
  }
  const tables=schema?.tables||[];
  const relations=(schema?.tables||[]).flatMap(t=>t.foreign_keys.map(f=>({...f,source:t.name})));
  return <TablePreferences.Provider value={profile?.page_size||25}><div className="app-shell" onKeyDownCapture={e=>{if((e.ctrlKey||e.metaKey)&&e.key==='Enter'&&view==='editor'){e.preventDefault();execute()}}}>
    <header className="topbar"><Brand/><nav className="legacy-nav" aria-label="Main navigation"><button className={view==='copilot'?'current':''} onClick={()=>setView('copilot')}>playground</button><button className={view==='dashboard'?'current':''} onClick={()=>setView('dashboard')}>dashboard</button><button className={view==='relations'?'current':''} onClick={()=>setView('relations')}>visualizer</button><button className={view==='analytics'?'current':''} onClick={()=>setView('analytics')}>analytics</button></nav><div className="topbar-right"><IconButton icon={theme==='dark'?Sun:Moon} className="icon-button" aria-label="Toggle theme" onClick={()=>setTheme(theme==='dark'?'light':'dark')}/><button className="profile-link" aria-label="Settings" onClick={()=>setView('settings')}><span className="avatar">{displayName?.[0]?.toUpperCase()||'U'}</span><span className="username">{displayName}{user.role==='admin'?' · Admin':''}</span><Settings2 size={18}/></button><IconButton icon={LogOut} className="icon-button" aria-label="Sign out" onClick={onLogout}/></div></header>
    <div className="work-area">
      <nav className="rail" aria-label="Workspace views">
        <IconButton icon={PanelLeft} className={sidebar?'rail-button active':'rail-button'} aria-label="Toggle database explorer" onClick={()=>setSidebar(!sidebar)}/>
        <span className="rail-label">advanced</span>
        <IconButton icon={Terminal} className={view==='editor'?'rail-button active':'rail-button'} aria-label="SQL editor" title="Advanced SQL editor" onClick={()=>setView('editor')}/>
        <IconButton icon={ShieldAlert} className={view==='writes'?'rail-button active':'rail-button'} aria-label="Database change permissions" title="Database change permissions" onClick={()=>setView('writes')}/>
        <IconButton icon={Users} className={view==='rooms'?'rail-button active':'rail-button'} aria-label="Shared playgrounds" title="Shared playgrounds" onClick={()=>setView('rooms')}/>
        <IconButton icon={Clock} className={view==='jobs'?'rail-button active':'rail-button'} aria-label="Background jobs" title="Background jobs" onClick={()=>setView('jobs')}/>
      </nav>
      {sidebar && !['settings','rooms'].includes(view) && <aside className="sidebar"><div className="side-section"><div className="section-head"><span>CONNECTIONS</span><IconButton icon={Plus} className="icon-button" aria-label="Add database" onClick={()=>setConnectOpen(true)}/></div><div className="connection-select"><Server size={16}/><select aria-label="Select database" value={active??''} onChange={e=>setActive(Number(e.target.value)||null)}><option value="">Select a database</option>{connections.filter(c=>c.is_active).map(c=><option value={c.id} key={c.id}>{c.connection_name}</option>)}</select></div>{current&&<p className="host"><span className="status-dot"/>{current.connection_host==='unknown'?(schema?.dialect||'Database'):current.connection_host}</p>}</div>
      <div className="side-section explorer"><div className="section-head"><span>SCHEMA EXPLORER</span><IconButton icon={RefreshCw} className="icon-button" aria-label="Refresh schema" disabled={!active||schemaLoading} onClick={()=>loadSchema(active)}/></div><div className="search-box"><Search size={15}/><input aria-label="Filter schema" placeholder="Search table names" maxLength={120} value={search} onChange={e=>setSearch(e.target.value)}/></div>
      <div className="table-tree">{schemaLoading?<div className="skeleton-group" aria-label="Loading schema"><div/><div/><div/></div>:!active?<p className="muted">Connect a database to browse tables.</p>:tables.length===0?<p className="muted">No matching tables.</p>:tables.map(t=><div key={t.name}><button className="tree-table" onClick={()=>setExpanded({...expanded,[t.name]:!expanded[t.name]})}>{expanded[t.name]?<ChevronDown size={14}/>:<ChevronRight size={14}/>}<Table2 size={15}/><span>{t.name}</span><small>{t.columns.length}</small></button>{expanded[t.name]&&<div className="tree-columns">{t.columns.map(c=><div className="tree-column" key={c.name}><span className={c.primary_key?'pk':'column-dot'}>{c.primary_key?'PK':'·'}</span><button title={'Insert '+c.name} onClick={()=>askAbout('Explain the '+c.name+' field in '+t.name)}>{c.name}</button><small>{c.type}</small></div>)}<button className="preview-link" onClick={()=>askAbout('Show the first 10 records in '+t.name)}>Ask to view records</button></div>}</div>)}</div>{schema&&<div className="catalog-paging"><small className="muted">{schema.matching_tables??schema.total_tables} matching tables · page {schema.page||1}</small>{(schema.has_next||schema.page>1)&&<div className="analytics-actions"><button disabled={schemaLoading||schema.page<=1} onClick={()=>loadSchema(active,schema.page-1)}>Previous tables</button><button disabled={schemaLoading||!schema.has_next} onClick={()=>loadSchema(active,schema.page+1)}>Next tables</button></div>}</div>}</div>
      {view==='editor'&&<div className="side-section saved-side"><div className="section-head"><span>SAVED QUERIES</span><IconButton icon={Plus} className="icon-button" aria-label="Save current query" disabled={!active} onClick={()=>{setSelectedSaved(null);setSaveName('');setSaveOpen(true)}}/></div>{saved.length?saved.map(q=><button className={'saved-item '+(selectedSaved?.id===q.id?'selected':'')} key={q.id} onClick={()=>openSaved(q)}><FileText size={14}/><span>{q.name}</span><small>v{q.version}</small></button>):<p className="muted">No saved queries</p>}</div>}</aside>}
      <main className="main-panel">
        {view!=='copilot'&&<div className="work-heading"><div><h1>{{editor:'SQL editor',dashboard:'Dashboard',analytics:'Data & reports',writes:'Database change permissions',rooms:'Shared playgrounds',settings:'Settings',jobs:'Background jobs',relations:'Database visualizer'}[view]}</h1><p className="muted">{{editor:'Advanced: type SQL directly if you prefer.',analytics:'Inspect data quality, make reusable reports, and export results. You can ask the playground to generate SQL first.',writes:'Allow the agent to make approved changes using separately configured credentials.',rooms:'Collaborate on a shared database conversation and draft.',settings:'Manage your account, AI providers, integrations and preferences.',jobs:'Run repetitive read-only tasks in the background.',relations:'See how your tables are connected.'}[view]}</p></div>{!['settings','rooms'].includes(view)&&(!active?<IconButton icon={Plus} className="primary" onClick={()=>setConnectOpen(true)}>Connect database</IconButton>:<span className="dialect-chip"><Database size={14}/>{schema?.dialect||'Database'}</span>)}</div>}
        {error&&<div role="alert" className="notice error workspace-error"><CircleAlert size={16}/><span>{error}</span><IconButton icon={X} className="icon-button" aria-label="Dismiss error" onClick={()=>setError('')}/></div>}
        {view==='editor'&&<><section className="editor-panel"><div className="editor-tabs"><span className="editor-active-tab"><Terminal size={15}/>{selectedSaved?.name||'Untitled query'}<span className="sql-ext">.sql</span></span><IconButton icon={Plus} className="icon-button" aria-label="New query" onClick={()=>{setSelectedSaved(null);setSqlText('');setSaveName('')}}/></div><div className="editor-toolbar"><IconButton icon={Play} className="primary run-button" disabled={busy||!active||!sqlText.trim()} onClick={()=>execute()}>{busy?'Running…':'Run query'}</IconButton><IconButton icon={GitBranch} disabled={busy||!active||!sqlText.trim()} onClick={()=>execute(true)}>Explain</IconButton><IconButton icon={Save} disabled={!active||!sqlText.trim()} onClick={()=>{setSaveName(selectedSaved?.name||'');setSaveOpen(true)}}>Save</IconButton><span className="shortcut">Ctrl / ⌘ + Enter</span></div><div className="editor-code"><CodeMirror value={sqlText} height="230px" theme={theme==='dark'?oneDark:'light'} extensions={editorExtensions} onChange={setSqlText} basicSetup={{lineNumbers:true,foldGutter:true,autocompletion:true,highlightActiveLine:true}}/></div><div className="editor-footer"><span><ShieldCheck size={14}/> Read-only SQL • max 500 rows</span><span>{sqlText.split('\n').length} lines</span></div></section>
        <section className="results-panel"><div className="results-tabs">{['Results','Chart','Plan','History','Saved','Versions'].map(t=><button className={t===tab?'selected-tab':''} key={t} onClick={()=>setTab(t)}>{t==='Results'?<Table2 size={15}/>:t==='History'?<History size={15}/>:t==='Plan'?<GitBranch size={15}/>:t==='Saved'?<BookOpen size={15}/>:<FileText size={15}/>} {t}</button>)}</div>
        {tab==='Results'&&<>{result?.success?<><div className="result-meta"><span><Check size={15}/> {result.row_count} rows {result.truncated?'(capped)':''}</span><span>{formatTime(result.execution_time)}</span><IconButton icon={Download} disabled={!result.data?.length} onClick={()=>exportCsv(result.data,result.columns)}>CSV</IconButton></div><DataTable rows={result.data||[]} columns={result.columns}/></>:<div className="empty"><Table2 size={30}/><h3>{result?'Query could not be executed':'Run your first query'}</h3><p>{result?result.message:active?'Results will appear here.':'Connect a database to get started.'}</p></div>}</>}
        {tab==='Chart'&&<div className="analytics-card">{result?.success?<ResultChart result={result} chart={result.chart}/>:<p className="muted">Execute a query to see chart suggestions.</p>}</div>}
        {tab==='Plan'&&(plan?.success?<DataTable rows={plan.execution_plan}/>:<div className="empty"><GitBranch size={26}/><h3>Execution plan</h3><p>Choose Explain to inspect the query plan without running the query.</p></div>)}
        {tab==='History'&&(history.length?<div className="list-wrap"><div className="list-actions"><span>Recent SQL queries</span><button onClick={async()=>{if(confirm('Clear query history for this connection?'))try{await api(base+'/history',{method:'DELETE'});refreshLists(active)}catch(e){setError(e.message)}}}>Clear history</button></div>{history.map(h=><button className="query-list-item" key={h.id} onClick={()=>{setSqlText(h.sql);setSelectedSaved(null)}}><span className={h.success?'good':'bad'}>{h.success?<Check size={16}/>:<CircleAlert size={16}/>}</span><code>{h.sql}</code><small>{formatTime(h.elapsed)}</small></button>)}</div>:<div className="empty"><History size={26}/><h3>No history yet</h3><p>Queries you run on this connection appear here.</p></div>)}
        {tab==='Saved'&&(saved.length?<div className="list-wrap">{saved.map(q=><div className="saved-row" key={q.id}><button className="query-list-item" onClick={()=>openSaved(q)}><FileText size={16}/><strong>{q.name}</strong><code>{q.sql}</code><small>v{q.version}</small></button><button onClick={()=>openVersions(q)}>Versions</button><IconButton icon={X} className="icon-button" aria-label={'Delete '+q.name} onClick={async()=>{if(confirm('Delete saved query?'))try{await api(base+'/saved/'+q.id,{method:'DELETE'});if(selectedSaved?.id===q.id)setSelectedSaved(null);refreshLists(active)}catch(e){setError(e.message)}}}/></div>)}</div>:<div className="empty"><Save size={26}/><h3>No saved queries</h3><p>Save a query to build your reusable SQL library.</p></div>)}
        {tab==='Versions'&&(versions.length?<div className="list-wrap">{versions.map(v=><button key={v.version} className="query-list-item" onClick={()=>setSqlText(v.sql)}><GitBranch size={16}/><strong>v{v.version}</strong><code>{v.sql}</code><small>{new Date(v.created_at).toLocaleDateString()}</small></button>)}</div>:<div className="empty"><GitBranch size={26}/><h3>Query versions</h3><p>Open a saved query's version history from the Saved tab.</p></div>)}</section></>}
        {view==='copilot'&&<Assistant key={active||'none'} active={active} current={current} schema={schema} api={api} post={post} DataTable={DataTable} exportCsv={exportCsv} mode={providerMode} onMode={setProviderMode} prefill={prefill} onPrefillConsumed={()=>setPrefill('')} onConnect={()=>setConnectOpen(true)} onOpenEditor={query=>{setSqlText(query);setSelectedSaved(null);setView('editor')}} onAnalyze={(query,label)=>{setAnalysisQuery({sql:query,label});setView('analytics')}} onWrites={()=>setView('writes')} onChanged={()=>{loadSchema(active);refreshLists(active)}}/>}
        {view==='dashboard'&&<Overview key={active||'none'} active={active} current={current} schema={schema} api={api} onConnect={()=>setConnectOpen(true)}/>}
        {view==='relations'&&<RelationshipGraph schema={schema} onOpen={table=>askAbout('Show the first 10 records in '+table)}/>}
        {view==='jobs'&&<Jobs key={active||'none'} active={active} api={api} post={post} sqlText={sqlText} onOpen={query=>{setSqlText(query);setView('editor')}}/>}
        {view==='rooms'&&<Rooms api={api} post={post} connections={connections} active={active} user={user} mode={providerMode} DataTable={DataTable} exportCsv={exportCsv} theme={theme} onConnect={()=>setConnectOpen(true)} onSettings={()=>setView('settings')} onReview={reviewRoomChange}/>}
        {view==='settings'&&<Settings api={api} post={post} profile={profile} onProfile={updateProfile} theme={theme} mode={providerMode} onMode={setProviderMode} onWrites={()=>setView('writes')} onAnalytics={()=>setView('analytics')}/>}
        {view==='writes'&&<Writes key={active||'none'} active={active} sqlText={sqlText} api={api} post={post}/>}
        {view==='analytics'&&<Analytics key={active||'none'} active={active} schema={schema} selectedQuery={analysisQuery} onAsk={()=>setView('copilot')} sqlText={sqlText} api={api} post={post} DataTable={DataTable} onOpen={converted=>{setSqlText(converted);setView('editor')}}/>}
      </main>
    </div>
    <footer className="statusbar"><span><span className="status-dot"/>{current?current.connection_name:'Not connected'}</span><span>{schema?.total_tables??0} tables</span><span className="status-right">sql agent 2.0</span><ShieldCheck size={13}/></footer>
    {connectOpen&&<ConnectDialog onClose={()=>setConnectOpen(false)} onCreated={c=>loadConnections(c.id)}/>}
    {saveOpen&&<div className="overlay" onClick={()=>setSaveOpen(false)}><section role="dialog" aria-modal="true" className="dialog" onClick={e=>e.stopPropagation()}><div className="dialog-head"><h2>{selectedSaved?'Save new version':'Save query'}</h2><IconButton icon={X} className="icon-button" aria-label="Close" onClick={()=>setSaveOpen(false)}/></div><form onSubmit={persist}><label>Query name<input value={saveName} onChange={e=>setSaveName(e.target.value)} required maxLength={120} autoFocus/></label><div className="dialog-actions"><button type="button" onClick={()=>setSaveOpen(false)}>Cancel</button><button className="primary">Save</button></div></form></section></div>}
  </div></TablePreferences.Provider>;
}

function App() {
  const [user,setUser]=useState(null),[loading,setLoading]=useState(true);
  const [logoutError,setLogoutError]=useState('');
  useEffect(()=>{
    const expire=()=>setUser(null);window.addEventListener('sessionexpired',expire);
    api('/auth/me').then(setUser).catch(()=>{}).finally(()=>setLoading(false));
    return()=>window.removeEventListener('sessionexpired',expire);
  },[]);
  async function logout(){
    try{await post('/auth/session/logout',{});setUser(null);setLogoutError('')}
    catch(e){setLogoutError(e.message)}
  }
  if(loading)return <div className="loading-screen"><Brand/><p>Opening workspace…</p></div>;
  return user?<><Workspace user={user} onLogout={logout}/>{logoutError&&<div role="alert" className="logout-error notice error">{logoutError}</div>}</>:<Auth onAuth={setUser}/>;
}
createRoot(document.getElementById('root')).render(<App/>);

if (import.meta.env.PROD && 'serviceWorker' in navigator && window.isSecureContext) {
  navigator.serviceWorker.register('/sw.js').catch(() => {});
}
