import { useEffect, useRef, useState, type FormEvent } from 'react'
import { DateTime } from 'luxon'
import { Camera, Loader2, Plus, Trash2, X } from 'lucide-react'
import { api } from './api'
import type { Entry, Exercise, Kind } from './types'

export const zone = 'America/Chicago'
export const formatDate = (value:string) => DateTime.fromISO(value, {zone}).toFormat('MMM d · h:mm a')
const names:Record<Kind,string> = {meals:'meal', workouts:'workout', study:'study session', water:'water intake', activities:'activity'}

export default function EntryForm({kind:initialKind, entry, inboxId, onClose, onSave}:{kind:Kind;entry?:Entry;inboxId?:number;onClose:()=>void;onSave:()=>void}) {
  const [kind,setKind] = useState<Kind>(initialKind)
  const [description,setDescription] = useState(''),[draftNotice,setDraftNotice] = useState('')
  const dialog = useRef<HTMLDialogElement>(null)
  const [busy,setBusy] = useState(false), [analyzing,setAnalyzing] = useState(false), [error,setError] = useState('')
  const [file,setFile] = useState<File>(), [preview,setPreview] = useState('')
  const [fields,setFields] = useState<Record<string,string>>({
    name:entry?.name||'', portions:entry?.portions||'1 serving', calories:String(entry?.calories??0), protein:String(entry?.protein??0), carbs:String(entry?.carbs??0), fat:String(entry?.fat??0),
    uncertainty_note:entry?.uncertainty_note||'', workout_type:entry?.workout_type||'Strength', minutes:String(entry?.minutes??30), subject:entry?.subject||'', milliliters:String(entry?.milliliters??250),
    category:entry?.category||'Personal', notes:entry?.notes||'', occurred_at: (entry?DateTime.fromISO(entry.occurred_at):DateTime.now()).setZone(zone).toFormat("yyyy-MM-dd'T'HH:mm"),
  })
  const [exercises,setExercises] = useState<Exercise[]>(entry?.exercises||[])
  useEffect(() => { dialog.current?.showModal(); return () => dialog.current?.close() }, [])
  useEffect(() => { if (!file) return; const url = URL.createObjectURL(file); setPreview(url); return () => URL.revokeObjectURL(url) }, [file])
  const change = (key:string,value:string) => setFields(f=>({...f,[key]:value}))
  function field(key:string,label:string,type='text',max?:number) {
    return <label>{label}<input name={key} value={fields[key]} type={type} required={key!=='notes'} min={type==='number'?0:undefined} max={max} step={type==='number'?'any':undefined} maxLength={type==='text'?200:undefined} onChange={e=>change(key,e.target.value)}/></label>
  }
  async function interpret() {
    setAnalyzing(true);setError('');setDraftNotice('')
    try {
      const result=await api<{kind:Kind;payload:Record<string,unknown>;message:string}>('/ai/log-draft',{method:'POST',body:JSON.stringify({message:description})})
      setKind(result.kind);setExercises([])
      setFields(f=>({...f,...Object.fromEntries(Object.entries(result.payload).filter(([key])=>key!=='exercises').map(([key,value])=>[key,key==='occurred_at'?DateTime.fromISO(String(value)).setZone(zone).toFormat("yyyy-MM-dd'T'HH:mm"):String(value)]))}))
      setDraftNotice(result.message)
    } catch(e){setError((e as Error).message)} finally {setAnalyzing(false)}
  }
  async function analyze() {
    if (!file && !inboxId) return
    setAnalyzing(true);setError('')
    try {const form = new FormData();if(file)form.append('file',file);const result = await api<Record<string,string|number>>(inboxId?`/ai/inbox/${inboxId}/meal`:'/ai/meal',{method:'POST',...(inboxId?{}:{body:form})});setFields(f=>({...f,...Object.fromEntries(Object.entries(result).map(([k,v])=>[k,String(v)]))}))}
    catch(e){setError((e as Error).message)} finally {setAnalyzing(false)}
  }
  async function submit(e:FormEvent) {
    e.preventDefault();setError('')
    const when=DateTime.fromISO(fields.occurred_at,{zone})
    if(!when.isValid || when.toFormat("yyyy-MM-dd'T'HH:mm")!==fields.occurred_at) {setError('This local time does not exist due to daylight saving time. Choose another time.');return}
    if(when.getPossibleOffsets().length>1) {setError('This local time occurs twice during the daylight saving transition. Choose a time outside the repeated hour.');return}
    const payload:Record<string,unknown> = {occurred_at:when.toUTC().toISO(),notes:fields.notes}
    const num=(key:string)=>Number(fields[key])
    if(kind==='meals') Object.assign(payload,{name:fields.name,portions:fields.portions,calories:num('calories'),protein:num('protein'),carbs:num('carbs'),fat:num('fat'),uncertainty_note:fields.uncertainty_note})
    if(kind==='workouts') Object.assign(payload,{workout_type:fields.workout_type,minutes:num('minutes'),exercises})
    if(kind==='study') Object.assign(payload,{subject:fields.subject,minutes:num('minutes')})
    if(kind==='water') Object.assign(payload,{milliliters:num('milliliters')})
    if(kind==='activities') Object.assign(payload,{name:fields.name,category:fields.category,minutes:num('minutes')})
    setBusy(true)
    try {
      if(inboxId) await api(`/inbox/${inboxId}/confirm-log`,{method:'POST',body:JSON.stringify(payload)})
      else if(kind==='meals'&&!entry) {const form=new FormData();form.append('payload',JSON.stringify(payload));if(file)form.append('file',file);await api('/meals/confirm',{method:'POST',body:form})}
      else await api(`/${kind}${entry?'/'+entry.id:''}`,{method:entry?'PUT':'POST',body:JSON.stringify(payload)})
      onSave()
    } catch(e){setError((e as Error).message)} finally {setBusy(false)}
  }
  return <dialog ref={dialog} onCancel={e=>{e.preventDefault();if(!busy&&!analyzing)onClose()}} className="modal"><form onSubmit={submit}>
    <div className="modal-title"><div><p className="eyebrow">A little progress, recorded</p><h2>{entry&&!inboxId?'Edit':'Log'} {names[kind]}</h2></div><button type="button" className="icon-button" aria-label="Close" disabled={busy||analyzing} onClick={onClose}><X/></button></div>
    {!entry&&!inboxId&&initialKind!=='meals'&&<div className="quick-log"><label>Describe what you did<textarea value={description} onChange={e=>setDescription(e.target.value)} maxLength={2000} placeholder="I worked out for 43 minutes yesterday at 6 pm"/></label><button type="button" className="button secondary" disabled={analyzing||busy||!description.trim()} onClick={interpret}>{analyzing?'Understanding…':'Fill in details'}</button><p className="small muted mt-3">Uses the current Chicago date and time unless you specify today, yesterday, a date (YYYY-MM-DD), or a time. Common phrases work without AI; other wording is sent to OpenAI when configured.</p>{draftNotice&&<p role="status" className="notice">{draftNotice}</p>}</div>}
    {kind==='meals'&&inboxId&&<div className="notice"><p>Review and confirm before this becomes a logged meal. Requesting analysis sends the Inbox photo to OpenAI.</p><button type="button" className="text-button" disabled={analyzing} onClick={analyze}>{analyzing?'Analyzing…':'Analyze Inbox photo'}</button></div>}
    {kind==='meals'&&!entry&&<div className="photo-upload">
      {preview&&<img src={preview} alt="Meal to review"/>}
      <div className="flex flex-wrap gap-2"><label className="button secondary"><Camera size={18}/> Take photo<input className="sr-only" type="file" accept="image/jpeg,image/png,image/webp" capture="environment" onChange={e=>setFile(e.target.files?.[0])}/></label><label className="button secondary">Choose photo<input className="sr-only" type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>setFile(e.target.files?.[0])}/></label>{file&&<button type="button" className="text-button" onClick={()=>{setFile(undefined);setPreview('')}}>Remove</button>}</div>
      <p className="muted small">JPEG, PNG or WebP · up to 8 MB. Analysis sends this photo to OpenAI. Nothing is saved until you confirm.</p>
      {file&&<button className="button primary" type="button" disabled={analyzing} onClick={analyze}>{analyzing?<Loader2 className="spin" size={18}/>:<Camera size={18}/>} {analyzing?'Estimating meal…':'Estimate with AI'}</button>}
    </div>}
    {kind==='meals'&&<><div className="form-grid">{field('name','Meal name')}{field('portions','Portions')}</div><div className="form-grid four">{field('calories','Calories (kcal)','number',20000)}{field('protein','Protein (g)','number',20000)}{field('carbs','Carbs (g)','number',20000)}{field('fat','Fat (g)','number',20000)}</div><p className="notice">{fields.uncertainty_note||'Nutrition is an estimate. Review the portions and totals before saving. Manual logging is always available.'}</p></>}
    {kind==='workouts'&&<><div className="form-grid">{field('workout_type','Workout type')}{field('minutes','Duration (minutes)','number',1440)}</div><div className="section-heading"><h3>Exercises</h3><button type="button" className="text-button" onClick={()=>setExercises([...exercises,{name:'',sets:3,reps:10,weight_kg:0}])}><Plus size={16}/> Add exercise</button></div>{exercises.map((exercise,index)=><div className="exercise" key={index}>{(['name','sets','reps','weight_kg'] as const).map(key=><label key={key}>{key==='weight_kg'?'Weight (kg)':key[0].toUpperCase()+key.slice(1)}<input aria-label={`Exercise ${index+1} ${key}`} required value={exercise[key]} type={key==='name'?'text':'number'} min={key==='sets'?1:0} step={key==='weight_kg'?'any':1} onChange={e=>setExercises(exercises.map((v,i)=>i===index?{...v,[key]:key==='name'?e.target.value:Number(e.target.value)}:v))}/></label>)}<button type="button" className="icon-button" aria-label="Remove exercise" onClick={()=>setExercises(exercises.filter((_,i)=>i!==index))}><Trash2 size={16}/></button></div>)}</>}
    {kind==='study'&&<div className="form-grid">{field('subject','Subject')}{field('minutes','Duration (minutes)','number',1440)}</div>}
    {kind==='water'&&field('milliliters','Water (ml)','number',10000)}
    {kind==='activities'&&<><div className="form-grid">{field('name','Activity name')}{field('category','Category')}</div>{field('minutes','Duration (minutes)','number',1440)}</>}
    <div className="form-grid">{field('occurred_at','Date & time · Chicago','datetime-local')}<label>Notes (optional)<textarea maxLength={4000} value={fields.notes} onChange={e=>change('notes',e.target.value)}/></label></div>
    {error&&<p role="alert" className="error">{error}</p>}<div className="modal-footer"><button type="button" className="button secondary" disabled={busy||analyzing} onClick={onClose}>Cancel</button><button className="button primary" disabled={busy||analyzing}>{busy?'Saving…':kind==='meals'&&(!entry||inboxId)?'Confirm & save meal':'Save '+names[kind]}</button></div>
  </form></dialog>
}
