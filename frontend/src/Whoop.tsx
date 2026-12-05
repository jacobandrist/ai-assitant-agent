import { useEffect, useState } from 'react'
import { api } from './api'
import { formatDate } from './EntryForm'

type WhoopRecord={id:string|number|null;cycle_id:number|null;start:string|null;end:string|null;created_at:string|null;sport_name:string;score_state:string;score:Record<string,unknown>|null}
type Status={configured:boolean;connected:boolean;synced_at:string|null;data:Record<string,WhoopRecord[]>;redirect_uri:string}
const metric=(row:WhoopRecord|undefined,key:string,suffix='')=>{const n=row?.score_state==='SCORED'?row.score?.[key]:null;return typeof n==='number'&&Number.isFinite(n)?`${Math.round(n*10)/10}${suffix}`:'Awaiting score'}
const date=(row:WhoopRecord|undefined)=>row&&(row.start||row.created_at)?formatDate((row.start||row.created_at)!):'No data synced'
export default function Whoop({settings=false,workoutPage=false}:{settings?:boolean;workoutPage?:boolean}){
 const [status,setStatus]=useState<Status>(),[error,setError]=useState(''),[busy,setBusy]=useState(false),[visibleWorkouts,setVisibleWorkouts]=useState(10),[workoutsOpen,setWorkoutsOpen]=useState(workoutPage)
 const load=()=>api<Status>('/whoop').then(setStatus).catch(e=>setError(e.message))
 useEffect(()=>{void load()},[])
 async function connect(){setBusy(true);setError('');try{const r=await api<{url:string}>('/whoop/connect',{method:'POST'});window.location.assign(r.url)}catch(e){setError((e as Error).message);setBusy(false)}}
 async function sync(){setBusy(true);setError('');try{setStatus(await api<Status>('/whoop/sync',{method:'POST'}));setVisibleWorkouts(10);window.dispatchEvent(new Event('whoop-synced'))}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 async function disconnect(){if(!window.confirm('Disconnect WHOOP and remove its locally synced data? Your manually logged records will stay.'))return;setBusy(true);setError('');try{await api('/whoop?confirmed=true',{method:'DELETE'});await load()}catch(e){setError((e as Error).message)}finally{setBusy(false)}}
 if(!settings&&!status?.connected)return null
 const recovery=status?.data.recovery?.[0],sleep=status?.data.sleep?.[0],cycle=status?.data.cycles?.[0]
 const recentWorkouts=status?.data.workouts?.filter(r=>!r.start||Date.parse(r.start)>=Date.parse(status.synced_at||new Date().toISOString())-30*86400000)||[]
 const result=new URLSearchParams(window.location.search).get('whoop')
 return <section className="card whoop-card"><div className="section-heading"><div><p className="eyebrow">CONNECTED HEALTH</p><h2>WHOOP</h2></div><span className="pill">{status?.connected?'Connected':'Not connected'}</span></div>
 {settings&&result&&<p className="notice">{result==='connected'?'WHOOP connected. Sync to load your latest data.':result==='cancelled'?'WHOOP connection was cancelled.':'WHOOP could not connect. Check the configuration and try again.'}</p>}
 {!status&&!error&&<p className="muted">Loading connection…</p>}
 {status&&!status.configured&&<p className="muted">Set up your WHOOP developer app, then add its client ID, secret and registered HTTPS callback URL to the server environment. See the WHOOP setup section in README. No credentials are entered here.</p>}
 {status?.connected?<><p className="small muted">{status.synced_at?`Last synced ${formatDate(status.synced_at)} · latest available readings`:'No data synced yet.'}</p><div className="whoop-metrics"><div><span>Recovery</span><strong>{metric(recovery,'recovery_score','%')}</strong><small>{date(recovery)}</small></div><div><span>Sleep performance</span><strong>{metric(sleep,'sleep_performance_percentage','%')}</strong><small>{date(sleep)}</small></div><div><span>Cycle strain</span><strong>{metric(cycle,'strain')}</strong><small>{date(cycle)}</small></div><div><span>Resting heart rate / HRV</span><strong>{metric(recovery,'resting_heart_rate',' bpm')} / {metric(recovery,'hrv_rmssd_milli',' ms')}</strong><small>{date(recovery)}</small></div></div>
 <details open={workoutsOpen} onToggle={e=>setWorkoutsOpen(e.currentTarget.open)}><summary>WHOOP workouts · last 30 days</summary>{!recentWorkouts.length&&<p className="muted">No WHOOP workouts in the last 30 days.</p>}{recentWorkouts.slice(0,visibleWorkouts).map(r=><div className="record" key={String(r.id)}><div><strong>{r.sport_name}</strong><p className="small muted">{date(r)}{r.start&&r.end?` · ${Math.max(0,Math.round((Date.parse(r.end)-Date.parse(r.start))/60000))} min`:''} · Strain {metric(r,'strain')}</p></div></div>)}{recentWorkouts.length>visibleWorkouts&&<button type="button" className="button secondary mt-3" onClick={()=>setVisibleWorkouts(n=>n+10)}>Load more workouts</button>}</details><p className="small muted mt-3">WHOOP workout minutes contribute to Movement and weekly/monthly charts. Matching manual workouts count once; energy burned is shown separately from food eaten. Sync is on demand; no background notifications or AI sharing.</p><div className="flex flex-wrap gap-3 mt-3"><button className="button secondary" disabled={busy} onClick={sync}>{busy?'Working…':'Sync WHOOP'}</button>{settings&&<><button className="text-button" disabled={busy||!status.configured} onClick={connect}>Reconnect</button><button className="text-button danger" disabled={busy} onClick={disconnect}>Disconnect WHOOP</button></>}</div></>:status?.configured&&<button className="button primary mt-4" disabled={busy} onClick={connect}>{busy?'Connecting…':'Connect WHOOP'}</button>}
 {error&&<p className="error mt-3" role="alert">{error}</p>}
 </section>
}
