import React from 'react';
import {ConditionalFare} from './ConditionalFare';
const name=(names:any,id:string)=>names?.zh||names?.en||id;
const dimensionLabel=(key:string)=>({included:'费用包含',excluded:'费用不含',fee_exclusions:'费用不含',hotel:'住宿安排',hotel_reference:'住宿参考',accommodation:'住宿安排',scope:'适用范围',departure:'出发安排',duration_days:'行程天数',long_drive_rest:'交通与休息',rooming:'房型与拼房',vehicle_reference:'车辆参考',group:'团型',applicability:'适用条件'} as Record<string,string>)[key]||'补充资料';
const value=(v:any):React.ReactNode=>Array.isArray(v?.items)?<ul>{v.items.map((item:any)=><li key={item.fact_id}>{typeof item.value==='object'?JSON.stringify(item.value):String(item.value)}</li>)}</ul>:v?.state==='unknown'||v?.value===null?'资料待确认':typeof v?.value==='object'?JSON.stringify(v.value):String(v?.value??'资料待确认');
function Material({id,reference,releaseId}:{id:string,reference:any,releaseId:string}){
 return <figure style={{margin:'16px 0'}}><img style={{maxWidth:'100%'}}
 src={'/__reception_beta/api/releases/'+encodeURIComponent(releaseId)+'/materials/'+encodeURIComponent(id)+'/content'}
 alt={reference?.caption||'线路参考素材'}/><figcaption>
 {reference?.caption&&<span>{reference.caption} · </span>}参考展示
 {reference?.location?.state!=='known'&&'；拍摄地点未核实'}
 {reference?.season?.state!=='known'&&'；拍摄季节未核实'}
 </figcaption></figure>;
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
 return <article className="panel"><small>工具结果 · {tool} · {r?.status}</small>
 {tool==='present'&&r?.kind==='introduction'&&<section><h3>线路图文介绍 · 演练</h3>
 {r.total_items!=null&&<p>本次第{r.start_item_index+1}至{r.next_item_index}项，共{r.total_items}项；{r.complete?'本介绍已记录完整':'尚有未介绍内容，后续由接待判断是否继续'}。</p>}
 {r.already_presented?<p>本版本介绍已记录，本次不重复展示。</p>:<p>已记录演练内容；不代表真实渠道送达。</p>}
 {r.items?.map((item:any)=><div key={item.id}>{item.kind==='text'?<p style={{whiteSpace:'pre-wrap'}}>{typeof item.value==='string'?item.value:JSON.stringify(item.value)}</p>:<Material id={item.material_id} reference={item.reference} releaseId={releaseId}/>}</div>)}</section>}
 {tool==='present'&&r?.cards?.map((card:any)=><section key={card.id}>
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
 {tool==='quote'&&<><p>报价依据 · 不代表预订确认</p>{r?.offers?.map((o:any)=><section key={o.offer_id}>
 <p><strong>{o.reference_only?'有条件参考价 · 出发日期未定':'指定日期团费'}</strong><br/>{o.currency} {o.amount} / {o.unit==='person'?'人':'团'}；团费合计 {o.currency} {o.total} · {o.party_size}人{o.departure&&' · '+o.departure}</p>
 <p>适用日期：{o.valid_from} 至 {o.valid_until}
 {!!o.eligibility?.weekdays?.length&&'；出发日：'+o.eligibility.weekdays.map((d:number)=>['周一','周二','周三','周四','周五','周六','周日'][d]).join('、')}
 {!!o.eligibility?.minimum_notice_days&&'；该价格提前条件：'+o.eligibility.minimum_notice_days+'天'}
 {!!o.eligibility?.excluded_dates?.length&&'；不适用日期：'+o.eligibility.excluded_dates.join('、')}</p>
 <p>仅为上述条件下的团费，不包含尚未确定的额外费用，不代表名额或预订已确认。</p></section>)}
 {r?.customer_prerequisites?.map((p:any)=><section key={p.token} aria-label="报价前待客户确认"><h4>报价前需说明并确认</h4><p>{p.description}</p><p>此方案尚未返回金额。说明条件后，由客户确认是否继续考虑；不代表预订或库存确认。</p></section>)}
 {r?.references?.map((o:any)=><section key={o.offer_id} aria-label="待确认参考价">
 <h4>参考价 · 适用条件尚未全部确认</h4>
 <p>{o.currency} {o.amount} / {o.unit==='person'?'人':'团'}；按{o.party_size}人估算团费 {o.currency} {o.reference_total}，非已确认报价。</p>
 <p>{o.description}</p>
 <p>{o.validity_state==='year_unconfirmed'?'资料未注明有效年份':'资料日期范围：'+o.valid_from+' 至 '+o.valid_until}{!!o.months?.length&&'；参考月份：'+o.months.join('、')}</p>
 {o.requested_departure&&<p>查询日期：{o.requested_departure}；不代表该日期适用此价。</p>}
 <p>不适用条件：{o.excluded_conditions.join('；')||'未列出，仍须核实完整条件'}</p>
 <p>待确认：{o.unconfirmed_conditions.join('；')}</p>
 <p>估算仅按上述单价与人数计算，不含未确认附加费用；未确认名额或预订。</p>
 </section>)}
 {[...(r?.conditional_offers||[]),...(r?.conditional_references||[])].map((o:any)=><ConditionalFare key={o.offer_id} offer={o}/>)}
 {r?.financial_terms_pending&&<p>附加费用或合同条件仍待审核，团费合计不代表全部旅行支出。</p>}{!!r?.missing?.length&&<p>报价仍有待核实资料；没有返回金额不代表服务不可提供，详情见执行记录。</p>}</>}
 {tool==='check_plan'&&<><p>已知行程时长 {r?.known_days} 天 / 客户可用时间 {r?.holiday_days==null?'未确认':r.holiday_days+' 天'}；待确认 {r?.unknown?.length||0} 项，冲突 {r?.conflicts?.length||0} 项。参考方案尚未预订。</p>
 {!!r?.customer_conditions?.length?<section><h4>方案关联的客户条件</h4>{r.customer_conditions.map((c:any)=><p key={c.field}>{({party_size:'同行人数',duration:'可用天数',dates:'日期',budget:'预算',accessibility:'无障碍需求'} as Record<string,string>)[c.field]||c.field}：{c.status==='changed'?'已发生变化，需要重新评估':c.status==='unchanged'?'与当前记录一致':'尚不能对应当前需求记录'}<br/>方案记录：{value(c.saved)}；当前记录：{value(c.current)}</p>)}<p>这里只核对已关联条件是否变化，不代表住宿、交通、价格或方案适合度已确认。</p></section>:<p>此方案尚未关联客户条件，不能据此判断已满足需求。</p>}</>}
 <details><summary>查看原始依据与执行记录</summary><pre>{JSON.stringify(event.data,null,2)}</pre></details>
 </article>
}
