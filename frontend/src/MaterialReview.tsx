import React,{useState} from 'react';

export function MaterialReview({catalogId,revision,item,disabled,onSaved,onError}:{catalogId:string,revision:number,item:any,disabled:boolean,onSaved:(v:any)=>void,onError:(s:string)=>void}){
 const [location,setLocation]=useState(item.location.value||''),[season,setSeason]=useState(item.season.value||''),[usage,setUsage]=useState(item.usage_permission?.state==='known'?String(item.usage_permission.value):''),[note,setNote]=useState(''),[busy,setBusy]=useState(false);
 const base='/__reception_beta/api/domain/catalog/'+catalogId+'/materials/'+item.id;
 async function save(){setBusy(true);try{
  const r=await fetch(base+'/metadata',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,location,season,usage_permission:usage===''?null:usage==='true',note})});
  const result=await r.json();if(!r.ok)throw Error(typeof result.detail==='string'?result.detail:JSON.stringify(result.detail));onSaved(result);
 }catch(e){onError(String(e))}finally{setBusy(false)}}
 return <fieldset disabled={disabled||busy}><legend>素材原件与核对</legend>
 {item.mime_type.startsWith('image/')?<img loading="lazy" src={base+'/preview'} alt={item.caption||'待核对原图'} style={{maxWidth:'100%',maxHeight:280,objectFit:'contain'}}/>:<a href={base+'/preview'} target="_blank" rel="noreferrer">查看原始文件</a>}
 <label>地点（未确认可留空）<input value={location} onChange={e=>setLocation(e.target.value)}/></label>
 <label>拍摄季节／适用季节（未知留空）<input value={season} onChange={e=>setSeason(e.target.value)}/></label>
 <label>允许向客户展示<select value={usage} onChange={e=>setUsage(e.target.value)}><option value="">未确认</option><option value="true">已确认可用</option><option value="false">不可用</option></select></label>
 <label>核对依据<textarea value={note} onChange={e=>setNote(e.target.value)} placeholder="例如供应商授权文件及页码、地点确认来源；不凭图片猜测"/></label>
 <button type="button" disabled={!note.trim()} onClick={()=>void save()}>保存素材核对（仍待审批）</button>
 </fieldset>
}
