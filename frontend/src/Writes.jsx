import React,{useState,useEffect} from 'react';
import {ShieldAlert,LockKeyhole} from 'lucide-react';

export default function Writes({active,sqlText,api,post}){
 const [status,setStatus]=useState(null),[credential,setCredential]=useState(''),[preview,setPreview]=useState(null),[ack,setAck]=useState(false),[audit,setAudit]=useState([]),[error,setError]=useState(''),[message,setMessage]=useState(''),[busy,setBusy]=useState(false);
 const base='/mutations/'+active;
 async function refresh(){if(active){const [s,a]=await Promise.all([api(base+'/status'),api(base+'/audit')]);setStatus(s);setAudit(a)}}
 useEffect(()=>{refresh().catch(e=>setError(e.message))},[]);
 useEffect(()=>{if(!preview)return;const id=setTimeout(()=>{setPreview(null);setAck(false);setMessage('Approval expired. Preview the SQL again.')},preview.expires_in*1000);return()=>clearTimeout(id)},[preview]);
 async function run(fn){setBusy(true);setError('');setMessage('');try{await fn()}catch(e){setError(e.message)}finally{setBusy(false)}}
 return <section className="results-panel analytics-card"><h2><ShieldAlert size={18}/> Approved SQL writes</h2><p>Read-only SQL is the default. This separate workflow uses explicitly configured write credentials and a single-use server approval. The preview never runs SQL.</p>
 {error&&<div role="alert" className="notice error">{error}</div>}{message&&<div role="status" className="notice">{message}</div>}
 {!active?<p>Select a connection.</p>:!status?<p>Loading mutation policy…</p>:!status.enabled?<div className="notice"><LockKeyhole size={16}/> Writes are disabled by the server operator.</div>:<>
 <h3>Write credentials</h3><p className="muted">{status.configured?'Configured. Replace or revoke the write credential below.':'Configure a separate least-privilege database role for the same database.'} {status.administrator?'Administrator: DDL and destructive operations permitted.':'User: insert and filtered update only.'}</p>
 <input type="password" value={credential} autoComplete="off" aria-label="Separate write connection URL" placeholder="Write connection URL" onChange={e=>setCredential(e.target.value)}/>
 <div className="analytics-actions"><button disabled={busy||!credential} onClick={()=>run(async()=>{await api(base+'/credentials',{method:'PUT',body:JSON.stringify({connection_url:credential})});setCredential('');setPreview(null);await refresh();setMessage('Write credentials configured.')})}>Save write credentials</button><button disabled={busy||!status.configured} onClick={()=>run(async()=>{await api(base+'/credentials',{method:'DELETE'});setPreview(null);await refresh();setMessage('Write credentials revoked.')})}>Revoke credentials</button></div>
 <h3>Prepare current editor statement</h3><pre>{sqlText}</pre><button disabled={busy||!status.configured||!sqlText.trim()} onClick={()=>run(async()=>{setPreview(await post(base+'/preview',{sql:sqlText}));setAck(false)})}>Preview SQL</button>
 {preview&&<div className="mutation-preview"><h3>Confirm exact SQL · {preview.kind}</h3><pre>{preview.sql}</pre><p>{preview.warning}</p><p>Approval expires in {preview.expires_in} seconds.</p><label className="consent"><input type="checkbox" checked={ack} onChange={e=>setAck(e.target.checked)}/> I reviewed this exact statement and understand that it may permanently modify the selected database.</label><div className="analytics-actions"><button disabled={busy||!ack} className="danger-button" onClick={()=>run(async()=>{const token=preview.token;setPreview(null);setAck(false);const result=await post(base+'/execute',{token});await refresh();setMessage('Committed. Affected rows: '+result.affected_rows)})}>Execute approved SQL</button><button onClick={()=>{setPreview(null);setAck(false)}}>Cancel</button></div></div>}
 <h3>Mutation audit</h3>{audit.length?audit.map(r=><div key={r.id} className="analytics-list"><div><strong>{r.kind} · {r.status}</strong><small>{new Date(r.created_at).toLocaleString()}</small><code>{r.sql}</code></div></div>):<p className="muted">No write approvals yet.</p>}</>}
 </section>
}
