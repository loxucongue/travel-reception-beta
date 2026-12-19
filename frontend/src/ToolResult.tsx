import React,{useEffect,useRef,useState} from 'react';
import {IntroductionPreview} from './IntroductionPreview';
import {QuoteView} from './QuoteView';
import {TripTiming} from './TripTiming';
const name=(names:any,id:string)=>names?.zh||names?.en||id;
const dimensionLabel=(key:string)=>({included:'费用包含',excluded:'费用不含',fee_exclusions:'费用不含',hotel:'住宿安排',hotel_reference:'住宿参考',accommodation:'住宿安排',scope:'适用范围',departure:'出发安排',duration_days:'行程天数',long_drive_rest:'交通与休息',rooming:'房型与拼房',vehicle_reference:'车辆参考',group:'团型',applicability:'适用条件'} as Record<string,string>)[key]||'补充资料';
const durationValue=(v:any):string|null=>{
 const labels:Record<string,string>={whole_trip:'含往返总时长',local_itinerary:'当地行程时长',unspecified:'时长范围未说明'};
 if(!v||typeof v!=='object'||!('days' in v)||!labels[v.scope])return null;
 const d=v.days;
 const days=typeof d==='number'?`${d}天`:d&&typeof d==='object'?d.min!=null&&d.max!=null?`${d.min}–${d.max}天`:d.min!=null?`至少${d.min}天`:d.max!=null?`不超过${d.max}天`:'天数未定':'天数未定';
 return `${labels[v.scope]}：${days}`;
};
function factValue(v:any):React.ReactNode{
 if(v?.applies_by==='party_size'&&Array.isArray(v.options)&&v.options.length&&v.options.every((x:any)=>
   Number.isInteger(x?.min_guests)&&Number.isInteger(x?.max_guests)&&x.min_guests>0&&x.max_guests>=x.min_guests&&typeof x.vehicle==='string')){
  return <div><strong>按人数参考车型</strong><ul>{v.options.map((x:any,i:number)=>
   <li key={i}>{x.min_guests===x.max_guests?x.min_guests:`${x.min_guests}–${x.max_guests}`} 位 · {x.vehicle}</li>)}</ul>
   {typeof v.scope==='string'&&<small>{v.scope}</small>}</div>;
 }
 return typeof v==='object'?JSON.stringify(v):String(v);
}
function Qualifiers({items}:{items:any[]|undefined}){
 return items?.length?<div role="note" aria-label="关联限定"><strong>需同时理解的说明</strong><ul>{items.map(item=><li key={item.id}>{factValue(item.value)}<Qualifiers items={item.qualifying_facts}/></li>)}</ul></div>:null;
}
const value=(v:any):React.ReactNode=>Array.isArray(v?.items)?<ul>{v.items.map((item:any)=><li key={item.fact_id}>{factValue(item.value)}<Qualifiers items={item.qualifying_facts}/></li>)}</ul>:v?.state==='unknown'||v?.value===null?'资料待确认':durationValue(v?.value)??(typeof v?.value==='object'?JSON.stringify(v.value):String(v?.value??'资料待确认'));
function Material({id,reference,releaseId,introLanguage,role,plain=false}:{id:string,reference?:any,releaseId:string,introLanguage?:string,role?:string,plain?:boolean}){
 const localized=!!introLanguage&&!['zh','en'].includes(introLanguage);
 const introLabel=role==='overview'
  ?(introLanguage==='en'?'Route overview':'行程概覽')
  :(introLanguage==='en'?'Scenery varies with the season and weather.':'風景參考，實際景色會隨季節與天氣變化。');
 const image=useRef<HTMLImageElement>(null);
 const [attempt,setAttempt]=useState(0),[failed,setFailed]=useState(false);
 const retry=()=>{setFailed(false);setAttempt(n=>n+1)};
 useEffect(()=>{const online=()=>{if(image.current?.complete&&!image.current.naturalWidth)retry()};window.addEventListener('online',online);return()=>window.removeEventListener('online',online)},[]);
 return <figure style={{margin:'16px 0'}}><img key={attempt} ref={image} style={{maxWidth:'100%'}} onError={()=>setFailed(true)} onLoad={()=>setFailed(false)}
 src={'/__reception_beta/api/releases/'+encodeURIComponent(releaseId)+'/materials/'+encodeURIComponent(id)+'/content'}
 alt={plain?(introLanguage==='en'?'Trip photo':'行程图片'):reference?.caption||(localized?'':'线路参考素材')}/>{failed&&<p role="status">图片暂未加载。<button type="button" onClick={retry}>重新加载图片</button></p>}{!plain&&<figcaption>
 {localized?<span lang={introLanguage} dir="auto">{reference?.caption}</span>:role?<span title={reference?.caption}>{introLabel}</span>:<>
 {reference?.caption&&<span>{reference.caption} · </span>}参考展示
 {reference?.location?.state!=='known'&&'；拍摄地点未核实'}
 {reference?.season?.state!=='known'&&'；拍摄季节未核实'}
 </>}
 </figcaption>}</figure>;
}
type DisplayItem={kind:'material',material_id:string}|{kind:'text',value:string};
function ReviewedItems({items,releaseId,language}:{items:DisplayItem[],releaseId:string,language?:string}){
 return <div className="intro-preview" lang={language}>
  {items.map((item,i)=>item.kind==='material'
    ?<Material key={i} plain id={item.material_id} releaseId={releaseId} introLanguage={language}/>
    :item.kind==='text'?<p key={i} dir="auto" style={{whiteSpace:'pre-wrap'}}>{item.value}</p>:null)}
 </div>;
}
function SourceDetail({dimension,data}:{dimension:string,data:any}){
 if(dimension!=='itinerary')return <div><strong>{dimensionLabel(dimension)}</strong>{value(data)}</div>;
 if(data?.state==='unknown'||!data?.days?.length)return <p>逐日安排：资料待确认</p>;
 return <div><strong>逐日安排 · 资料原文</strong>{data.days.map((day:any)=><section key={day.day}>
 <h4>第{day.day}天</h4>{day.state==='unknown'||(!day.activities?.length&&!day.activity_labels?.length)?<p>活动资料待确认</p>:value({items:day.activities?.length?day.activities:day.activity_labels})}
 <p>当晚住宿：{value(day.overnight)}</p><p>交通：{value(day.transport)}</p>
 </section>)}</div>;
}
export function ToolResult({event,releaseId}:{event:any,releaseId:string}){
 if(event.kind==='progress') return <details className="panel"><summary>查询进度 · 非正式回复</summary><p>{event.data.content}</p></details>;
 const {name:tool,result:r}=event.data;
 const localized=!!r?.display_language&&!['zh','en'].includes(r.display_language);
 const reviewed=tool==='present'&&r?.cards?.some((card:any)=>Array.isArray(card.display_items));
 return <article className="panel">{!reviewed&&<small>工具结果 · {tool} · {r?.status}</small>}
 {r?.reason==='locale_resource_unavailable'&&<p role="status">当前语言资源不可用，未展示。请核对 {r.display_language} · {(r.missing_items||r.missing).join('、')}</p>}
 {tool==='present'&&r?.kind==='introduction'&&<section><h3>线路图文介绍 · 演练</h3>
 {r.total_items!=null&&<p>{r.introduction_variant==='switch'?'换线简版':'完整介绍'} · 本次展示第{r.shown_indices?.map((i:number)=>i+1).join('、')||`${r.start_item_index+1} 至 ${r.next_item_index}`}项，共{r.total_items}项。{r.complete?'本介绍已记录完整':'尚有未介绍内容，后续由接待判断是否继续'}。</p>}
 {r.already_presented?<p>本版本介绍已记录，本次不重复展示。</p>:<p>已记录演练内容；不代表真实渠道送达。</p>}
 <IntroductionPreview items={r.items||[]} image={item=><Material id={item.material_id} reference={item.reference} releaseId={releaseId} introLanguage={r.display_language} role={item.image_role}/>}/></section>}
 {tool==='present'&&r?.cards?.map((card:any)=>Array.isArray(card.display_items)
 ?<ReviewedItems key={card.id} items={card.display_items} releaseId={releaseId} language={r.detail?.language||r.display_language}/>
 :<section key={card.id}>
 <h3>{name(card.names,card.id)}</h3><p>{card.summary}</p><p>{card.reason}</p>
 {card.duration_days?.state==='known'&&<p>{card.duration_days.value} 天</p>}
 {!!Object.keys(card.details||{}).length&&<section aria-label="资料原文"><h4>资料原文</h4>
 {Object.entries(card.details).map(([key,data])=><SourceDetail key={key} dimension={key} data={data}/>)}
 <p>仅展示本次选取的资料；未列出或待确认，不代表服务不包含。</p></section>}
 {!!card.applicable_rules?.length&&<details><summary>适用条件</summary><pre>{JSON.stringify(card.applicable_rules,null,2)}</pre></details>}
 {card.material_ids.map((id:string)=><Material key={id} id={id} reference={card.material_references?.find((r:any)=>r.id===id)} releaseId={releaseId}/>)}
 </section>)}
 {tool==='compare_options'&&r?.options&&<div style={{overflowX:'auto'}}><table><thead><tr><th>比较项目</th>{r.options.map((o:any)=><th key={o.id}>{name(o.names,o.id)}</th>)}</tr></thead><tbody>
 {Object.keys(r.options[0]?.dimensions||{}).filter(key=>key!=='itinerary').map(key=><tr key={key}><th>{key}</th>{r.options.map((o:any)=><td key={o.id}>{value(o.dimensions[key])}</td>)}</tr>)}
 {r.itinerary_comparison&&[...r.itinerary_comparison.shared,...r.itinerary_comparison.differences].map((row:any)=><tr key={row.label}><th>{row.label}</th>{r.options.map((o:any)=><td key={o.id}>{row.occurrences[o.id]?.length?row.occurrences[o.id].map((v:any)=>'第'+v.day+'天').join('、'):'未列入已核对活动；不等于确定不含'}</td>)}</tr>)}
 </tbody></table></div>}
 {r?.itinerary_comparison&&<p>以上按原文活动逐项比较；没有交通和住宿依据时不推测车程、住宿地点或海拔。完整逐日原文见执行记录。</p>}
 {tool==='quote'&&<QuoteView result={r}/>}
 {tool==='present'&&r?.kind==='quote'&&<section><h3>{localized?r.names?.[r.display_language]||r.product_id:r.display_language==='en'?(r.names?.en||r.names?.zh||'Quotation'):(r.names?.zh||r.names?.en||'报价')}</h3>{r.already_presented?<p>{r.display_language==='en'?'This quotation has already been shown.':'本报价已经展示，本次不重复显示。'}</p>:<QuoteView result={localized?r:r.quotation} language={r.display_language}/>}</section>}
 {tool==='check_plan'&&<><p>已知行程时长 {r?.known_days} 天 / 客户可用时间 {r?.holiday_days==null?'未确认':r.holiday_days+' 天'}；待确认 {r?.unknown?.length||0} 项，冲突 {r?.conflicts?.length||0} 项。参考方案尚未预订。</p>
 {r?.checks?.journey_to_and_from_itinerary?.status==='not_checked'&&<p>尚未核实出发地与行程起终点之间的往返交通，不能仅凭线路天数判断全程是否排得下。</p>}
 {!!r?.customer_conditions?.length?<section><h4>方案关联的客户条件</h4>{r.customer_conditions.map((c:any)=><p key={c.field}>{({party_size:'同行人数',duration:'可用天数',dates:'日期',budget:'预算',accessibility:'无障碍需求'} as Record<string,string>)[c.field]||(c.field.startsWith('dates:')?'日期条件':c.field)}：{c.status==='changed'?'已发生变化，需要重新评估':c.status==='unchanged'?'与当前记录一致':'尚不能对应当前需求记录'}<br/>方案记录：{c.field.startsWith('dates:')?<TripTiming claim={c.saved}/>:value(c.saved)}；当前记录：{c.field.startsWith('dates:')?<TripTiming claim={c.current}/>:value(c.current)}</p>)}<p>这里只核对已关联条件是否变化，不代表住宿、交通、价格或方案适合度已确认。</p></section>:<p>此方案尚未关联客户条件，不能据此判断已满足需求。</p>}</>}
 {!reviewed&&<details><summary>查看原始依据与执行记录</summary><pre>{JSON.stringify(event.data,null,2)}</pre></details>}
 </article>
}
