import React,{useState} from 'react';
export function ModuleDetails({catalogId,revision,item,disabled,onSaved,onError}:{catalogId:string,revision:number,item:any,disabled:boolean,onSaved:(v:any)=>void,onError:(s:string)=>void}){
 const text=(v:any)=>v==null?'':typeof v==='string'?v:JSON.stringify(v);
 const [overnight,setOvernight]=useState(text(item.overnight.value)),[transport,setTransport]=useState(text(item.transport.value)),[note,setNote]=useState(''),[busy,setBusy]=useState(false);
 async function save(){setBusy(true);try{
  const r=await fetch('/__reception_beta/api/domain/catalog/'+catalogId+'/modules/'+item.id+'/details',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,overnight,transport,note})});
  const result=await r.json();if(!r.ok)throw Error(typeof result.detail==='string'?result.detail:JSON.stringify(result.detail));onSaved(result);
 }catch(e){onError(String(e))}finally{setBusy(false)}}
 return <fieldset disabled={disabled||busy}><legend>当日住宿与交通</legend>
 <p>只填写资料明确的安排与适用条件；未知留空。保存后仍需审核条目并重新编译版本。</p>
 <label>当晚住宿<textarea value={overnight} onChange={e=>setOvernight(e.target.value)}/></label>
 <label>交通安排与已确认耗时<textarea value={transport} onChange={e=>setTransport(e.target.value)}/></label>
 {['overnight','transport'].map(key=><details key={key}><summary>{key==='overnight'?'住宿来源':'交通来源'}</summary>{item[key].evidence.map((v:any,i:number)=><blockquote key={i}>{v.quote}<br/>{v.source_id} · {v.pointer}<br/>{v.sha256}</blockquote>)}</details>)}
 <label>住宿交通修订依据<textarea value={note} onChange={e=>setNote(e.target.value)}/></label>
 <button type="button" disabled={!note.trim()} onClick={()=>void save()}>保存住宿交通（待审核）</button>
 </fieldset>
}
