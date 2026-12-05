import React from 'react';

export function PricePrerequisiteEditor({item,onChange}:{item:any,onChange:(patch:any)=>void}){
 const rows=item.prerequisites||[];
 const replace=(index:number,patch:any)=>onChange({prerequisites:rows.map((r:any,i:number)=>i===index?{...r,...patch,status:'imported'}:r)});
 return <fieldset><legend>报价前需说明并由客户确认</legend>
 <p>只填写确有业务依据的特殊条件。普通报价保持无需额外确认；修改后必须重新审核。AI根据上下文理解确认，不要求客户使用固定句子。</p>
 {rows.map((r:any,i:number)=><fieldset key={r.id}><legend>条件 {i+1} · {r.status}</legend>
 <label>需说明和确认的内容<textarea value={r.description} onChange={e=>replace(i,{description:e.target.value})}/></label>
 <label>本条件来源依据<textarea value={r.evidence[0]?.quote||''} onChange={e=>replace(i,{evidence:[{source_id:r.id,source_kind:'operator_review',quote:e.target.value}]})}/></label>
 <button type="button" onClick={()=>onChange({prerequisites:rows.filter((_:any,n:number)=>i!==n)})}>移除此确认条件</button>
 </fieldset>)}
 <button type="button" onClick={()=>onChange({prerequisites:[...rows,{id:crypto.randomUUID(),description:'',status:'imported',evidence:[{source_id:item.id,source_kind:'operator_review',quote:''}]}]})}>添加报价前确认条件</button>
 </fieldset>;
}
