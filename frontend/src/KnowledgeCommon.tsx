import { useState, type ReactNode } from 'react'
import { api, token } from './api'
import type { Attachment, Named } from './knowledgeTypes'

export function ErrorNote({error}:{error:string}) {return error?<p className="error" role="alert">{error}</p>:null}
export function EmptyNote({children}:{children:ReactNode}) {return <div className="empty"><p>{children}</p></div>}
export function SelectMany({label,options,value,onChange}:{label:string;options:Named[];value:number[];onChange:(ids:number[])=>void}) {
 return <fieldset className="multi-select"><legend>{label}</legend>{options.length?options.map(o=><label key={o.id}><input type="checkbox" checked={value.includes(o.id)} onChange={e=>onChange(e.target.checked?[...value,o.id]:value.filter(id=>id!==o.id))}/>{o.name}</label>):<p className="muted small">Create {label.toLowerCase()} in Knowledge first.</p>}</fieldset>
}
export function AttachmentLink({attachment}:{attachment:Attachment}) {
 const [error,setError]=useState('')
 async function download(){try{const response=await fetch(`/api/inbox/attachments/${attachment.id}`,{headers:token()?{Authorization:`Bearer ${token()}`}:{}});if(!response.ok)throw Error('Attachment could not be opened.');const url=URL.createObjectURL(await response.blob());const anchor=document.createElement('a');anchor.href=url;anchor.download=attachment.filename;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000)}catch(e){setError((e as Error).message)}}
 return <span><button className="text-button" onClick={download}>{attachment.filename}</button><ErrorNote error={error}/></span>
}
export const post=(path:string,body?:unknown)=>api(path,{method:'POST',...(body===undefined?{}:{body:JSON.stringify(body)})})
