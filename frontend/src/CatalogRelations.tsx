import React from 'react';
import {ObjectSelect} from './ConsoleManage';
const name=(x:any)=>x?.names?.zh||x?.names?.en||x?.caption||x?.description||x?.id;
export function CatalogRelations({item,data,onChange}:{item:any;data:any;onChange:(v:any)=>void}){
 const choices:Record<string,any[]>={destination_ids:data.entities.filter((v:any)=>v.kind==='destination'),module_ids:data.entities.filter((v:any)=>v.kind==='module'),experience_ids:data.entities.filter((v:any)=>v.kind==='experience'),material_ids:data.materials.filter((v:any)=>v.entity_ids.includes(item.id)),offer_ids:data.prices.filter((v:any)=>v.product_id===item.id)};
 const labels:Record<string,string>={destination_ids:'目的地',module_ids:'逐日模块（按选择顺序）',experience_ids:'景点体验',material_ids:'素材（先在素材页绑定产品）',offer_ids:'报价方案'};
 return <details><summary>目的地与关联内容</summary><label>供应商<input value={item.supplier_id||''} onChange={e=>onChange({...item,supplier_id:e.target.value||null})}/></label>{Object.keys(choices).map(k=><fieldset key={k}><legend>{labels[k]}</legend><ol>{(item[k]||[]).map((id:string,i:number)=><li key={id}>{name(choices[k].find(v=>v.id===id))||id}<button type="button" disabled={!i} onClick={()=>{const ids=[...item[k]];[ids[i-1],ids[i]]=[ids[i],ids[i-1]];onChange({...item,[k]:ids})}}>上移</button><button type="button" onClick={()=>onChange({...item,[k]:item[k].filter((v:string)=>v!==id)})}>移除关联</button></li>)}</ol><ObjectSelect label={'添加'+labels[k]} value="" entities={choices[k].filter(v=>!(item[k]||[]).includes(v.id))} onChange={v=>{if(v)onChange({...item,[k]:[...(item[k]||[]),v]})}}/></fieldset>)}</details>
}

export function IntroductionItems({item,data,onChange}:{item:any;data:any;onChange:(v:any)=>void}){
 const route=data.entities.find((v:any)=>v.id===item.product_id);
 const choices=[...(route?.facts||[]).map((v:any)=>({key:'fact:'+v.id,kind:'fact',id:v.id,label:'文字 · '+v.key})),...data.materials.filter((v:any)=>v.entity_ids.includes(item.product_id)).map((v:any)=>({key:'material:'+v.id,kind:'material',id:v.id,label:'图片 · '+v.caption}))];
 return <div className="cw-row"><select aria-label="添加介绍内容" value="" onChange={e=>{const v=choices.find(x=>x.key===e.target.value);if(v)onChange({...item,items:[...item.items,{id:crypto.randomUUID(),kind:v.kind,reference_id:v.id}]})}}><option value="">添加文字或关联图片</option>{choices.map(v=><option key={v.key} value={v.key}>{v.label}</option>)}</select><p>只引用本产品的事实及已关联图片；顺序可以上移、下移、删除。</p></div>
}
