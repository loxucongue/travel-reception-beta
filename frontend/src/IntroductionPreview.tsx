import React from 'react';

const headings:Record<string,string>={
 included:'团费包含', excluded:'需另付 · 团费不含', route_outline:'行程安排',
 group_terms:'团型说明', travel_pace:'行程节奏', shopping:'购物安排',
 accommodation_spec:'住宿安排', arrival_departure:'接送安排',
};
function PublicText({value}:{value:unknown}){
 if(typeof value==='string'||typeof value==='number')return <p style={{whiteSpace:'pre-wrap'}}>{value}</p>;
 if(Array.isArray(value)&&value.length)return <ul>{value.map((v,i)=><li key={i}><PublicText value={v}/></li>)}</ul>;
 return <p role="note">此项需核实后说明</p>;
}

// Display-only translation. Any source revision falls back to the source wording.
const eligibilityLabels=new Map([
 ['Apply actual document, age, guide and operating conditions; the market label is not an entry rule.',
  '实际适用条件需结合证件、年龄、导游服务及运营安排核对，不能仅凭市场名称判断。']
]);
function Limits({facts}:{facts:any[]}){
 return <>{facts?.map(f=><div key={f.id} role="note" className="intro-limit">
  {f.key==='product_scope'&&typeof f.value?.eligibility==='string'?
   <><strong>适用条件</strong><PublicText value={eligibilityLabels.get(f.value.eligibility)??f.value.eligibility}/></>:
   f.key==='accommodation_spec'&&typeof f.value?.source_label==='string'&&f.value.equivalent_star_rating?.state==='unknown'?
   <>住宿标注为「{f.value.source_label}」，对应星级待确认。</>:
   <><strong>适用条件</strong><PublicText value={f.value}/></>}
  <Limits facts={f.qualifying_facts}/>
 </div>)}</>;
}

export function IntroductionPreview({items,image}:{items:any[],image:(v:any)=>React.ReactNode}){
 const text=items.filter(item=>item.kind==='text');
 const common=(text[0]?.qualifying_facts||[]).filter((f:any)=>text.every(i=>i.qualifying_facts?.some((x:any)=>x.id===f.id)));
 return <div className="intro-preview">
  {items.map(item=><div key={item.id}>{item.kind==='text'?<>
   {headings[item.fact_key]&&<strong>{headings[item.fact_key]}</strong>}
   <PublicText value={item.value}/>
   <Limits facts={item.qualifying_facts?.filter((f:any)=>!common.some((c:any)=>c.id===f.id))}/>
  </>:image(item)}</div>)}
  <Limits facts={common}/>
 </div>;
}
