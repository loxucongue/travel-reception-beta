import React from 'react';

export function ReferencePriceEditor({item,onChange}:{item:any,onChange:(patch:any)=>void}){
 const terms=item.reference_terms;
 if(item.kind!=='reference')return null;
 if(!terms)return <p>缺少经审核的参考价条件，此价格不能用于接待。</p>;
 const change=(patch:any)=>onChange({reference_terms:{...terms,...patch,status:'imported'}});
 return <fieldset><legend>参考价适用说明</legend>
 <p>这是参考金额，不能直接转成指定日期报价。修改后须保存并重新审核，已发布版本不变。</p>
 <label>适用范围<textarea value={terms.description} onChange={e=>change({description:e.target.value})}/></label>
 <fieldset><legend>参考月份（均不选表示未限定月份）</legend><div className="reference-months">{Array.from({length:12},(_,i)=>i+1).map(m=><label key={m}><input type="checkbox" checked={terms.months.includes(m)} onChange={e=>change({months:e.target.checked?[...terms.months,m].sort((a,b)=>a-b):terms.months.filter((n:number)=>n!==m)})}/>{m}月</label>)}</div></fieldset>
 <label>不适用条件（每行一项）<textarea value={terms.exclusions.join('\n')} onChange={e=>change({exclusions:e.target.value.split('\n')})} onBlur={()=>change({exclusions:terms.exclusions.map((s:string)=>s.trim()).filter(Boolean)})}/></label>
 <label>待确认事项（每行一项）<textarea value={terms.unconfirmed.join('\n')} onChange={e=>change({unconfirmed:e.target.value.split('\n')})} onBlur={()=>change({unconfirmed:terms.unconfirmed.map((s:string)=>s.trim()).filter(Boolean)})}/></label>
 <p>年份不明时保留空的有效日期，不补填今年。节假日名称不等于已确认的供应商日期范围。</p>
 </fieldset>
}
