import React from 'react';
const name=(names:any,id:string)=>names?.zh||names?.en||id;
const value=(v:any):React.ReactNode=>Array.isArray(v?.items)?<ul>{v.items.map((item:any)=><li key={item.fact_id}>{typeof item.value==='object'?JSON.stringify(item.value):String(item.value)}</li>)}</ul>:v?.state==='unknown'||v?.value===null?'资料待确认':typeof v?.value==='object'?JSON.stringify(v.value):String(v?.value??'资料待确认');
export function ToolResult({event,releaseId}:{event:any,releaseId:string}){
 if(event.kind==='progress') return <details className="panel"><summary>查询进度 · 非正式回复</summary><p>{event.data.content}</p></details>;
 const {name:tool,result:r}=event.data;
 return <article className="panel"><small>工具结果 · {tool} · {r?.status}</small>
 {tool==='present'&&r?.cards?.map((card:any)=><section key={card.id}>
 <h3>{name(card.names,card.id)}</h3><p>{card.summary}</p><p>{card.reason}</p>
 {card.duration_days?.state==='known'&&<p>{card.duration_days.value} 天</p>}
 {card.material_ids.map((id:string)=><img key={id} loading="lazy" style={{maxWidth:'100%',maxHeight:320,objectFit:'contain'}}
 src={'/__reception_beta/api/releases/'+encodeURIComponent(releaseId)+'/materials/'+encodeURIComponent(id)+'/content'} alt={name(card.names,card.id)+'参考素材'}/>)}
 </section>)}
 {tool==='compare_options'&&r?.options&&<div style={{overflowX:'auto'}}><table><thead><tr><th>比较项目</th>{r.options.map((o:any)=><th key={o.id}>{name(o.names,o.id)}</th>)}</tr></thead><tbody>
 {Object.keys(r.options[0]?.dimensions||{}).filter(key=>key!=='itinerary').map(key=><tr key={key}><th>{key}</th>{r.options.map((o:any)=><td key={o.id}>{value(o.dimensions[key])}</td>)}</tr>)}
 {r.itinerary_comparison&&[...r.itinerary_comparison.shared,...r.itinerary_comparison.differences].map((row:any)=><tr key={row.label}><th>{row.label}</th>{r.options.map((o:any)=><td key={o.id}>{row.occurrences[o.id]?.length?row.occurrences[o.id].map((v:any)=>'第'+v.day+'天').join('、'):'未列入已核对活动；不等于确定不含'}</td>)}</tr>)}
 </tbody></table></div>}
 {r?.itinerary_comparison&&<p>以上按原文活动逐项比较；没有交通和住宿依据时不推测车程、住宿地点或海拔。完整逐日原文见执行记录。</p>}
 {tool==='quote'&&<><p>报价依据 · 不代表预订确认</p>{r?.offers?.map((o:any)=><p key={o.offer_id}>{o.currency} {o.amount} / {o.unit==='person'?'人':'团'}；团费合计 {o.currency} {o.total} · {o.departure} · {o.party_size}人</p>)}
 {r?.financial_terms_pending&&<p>附加费用或合同条件仍待审核，团费合计不代表全部旅行支出。</p>}{!!r?.missing?.length&&<p>尚缺：{r.missing.join('、')}</p>}</>}
 {tool==='check_plan'&&<p>已知行程时长 {r?.known_days} 天 / 可用 {r?.holiday_days} 天；待确认 {r?.unknown?.length||0} 项，冲突 {r?.conflicts?.length||0} 项。参考方案尚未预订。</p>}
 <details><summary>查看原始依据与执行记录</summary><pre>{JSON.stringify(event.data,null,2)}</pre></details>
 </article>
}
