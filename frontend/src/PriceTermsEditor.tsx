import React,{useState} from 'react';

export function PriceTermsEditor({catalogId,revision,item,disabled,onSaved,onError}:{catalogId:string,revision:number,item:any,disabled:boolean,onSaved:(v:any)=>void,onError:(s:string)=>void}){
 const [base,setBase]=useState(item.calculation?.base_amount??item.amount??''),[adjustments,setAdjustments]=useState<{label:string,amount:string}[]>(item.calculation?.adjustments||[]);
 const [weekdays,setWeekdays]=useState<number[]>(item.eligibility?.weekdays||[]),[notice,setNotice]=useState(String(item.eligibility?.minimum_notice_days??0)),[excluded,setExcluded]=useState((item.eligibility?.excluded_dates||[]).join('\n')),[note,setNote]=useState(''),[busy,setBusy]=useState(false);
 async function save(){setBusy(true);try{
 const r=await fetch('/__reception_beta/api/domain/catalog/'+catalogId+'/prices/'+item.id+'/terms',{method:'PUT',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,base_amount:base,adjustments,weekdays,minimum_notice_days:Number(notice),excluded_dates:excluded.split(/\s+/).filter(Boolean),note})});
 const result=await r.json();if(!r.ok)throw Error(typeof result.detail==='string'?result.detail:JSON.stringify(result.detail));onSaved(result);
 }catch(e){onError(String(e))}finally{setBusy(false)}}
 return <details><summary>维护计算与出发条件</summary><fieldset disabled={disabled||busy}>
 <p>金额由服务端精确计算；优惠填写负数，加价填写正数。此操作保留原有未结构化条款，不会自动让条件报价变为可直接报价。</p>
 <label>原始单价<input inputMode="decimal" value={base} onChange={e=>setBase(e.target.value)}/></label>
 {adjustments.map((a,i)=><div key={i}><label>调整说明<input value={a.label} onChange={e=>setAdjustments(adjustments.map((v,n)=>n===i?{...v,label:e.target.value}:v))}/></label><label>调整金额<input inputMode="decimal" value={a.amount} onChange={e=>setAdjustments(adjustments.map((v,n)=>n===i?{...v,amount:e.target.value}:v))}/></label><button type="button" onClick={()=>setAdjustments(adjustments.filter((_,n)=>n!==i))}>删除此调整</button></div>)}
 <button type="button" onClick={()=>setAdjustments([...adjustments,{label:'',amount:'0'}])}>添加优惠或加价</button>
 <fieldset><legend>可出发星期（均不选表示无星期限制）</legend>{['一','二','三','四','五','六','日'].map((label,i)=><label key={i}><input type="checkbox" checked={weekdays.includes(i)} onChange={e=>setWeekdays(e.target.checked?[...weekdays,i].sort():weekdays.filter(n=>n!==i))}/>星期{label}</label>)}</fieldset>
 <label>需提前天数<input type="number" min="0" value={notice} onChange={e=>setNotice(e.target.value)}/></label>
 <label>不适用日期（每行YYYY-MM-DD）<textarea value={excluded} onChange={e=>setExcluded(e.target.value)}/></label>
 <label>价格与条件依据<textarea value={note} onChange={e=>setNote(e.target.value)} placeholder="来源文件、页码，以及本次确认的优惠/日期条件"/></label>
 <button type="button" disabled={!note.trim()||!base.trim()} onClick={()=>void save()}>保存计算条件（待审核）</button>
 </fieldset></details>
}
