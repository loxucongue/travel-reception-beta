import React from 'react';
import {ConditionalFare, DepartureDates} from './ConditionalFare';

export function QuoteView({result:r,language='zh'}:{result:any,language?:'zh'|'en'}){
 const t=(zh:string,en:string)=>language==='en'?en:zh;
 const group=(v:string)=>v==='shared'?t('拼团','Shared tour'):v==='private'?t('独团','Private tour'):v==='custom'?t('定制','Custom tour'):t('团型待核实','Group type unconfirmed');
 const unit=(v:string)=>v==='person'?t('人','person'):v==='group'?t('团','group'):v==='person_trip'?t('人／全程','person / trip'):v==='room'?t('间','room'):v;
 const count=(r?.offers?.length||0)+(r?.references?.length||0)+(r?.conditional_offers?.length||0)+(r?.conditional_references?.length||0);
 const closed=!count&&r?.departure_check?.status==='success'&&r.departure_check.departure&&r.departure_check.evidence?.length>0&&r.departure_check.matches?.some((m:any)=>m.field==='unavailable_ranges');
 return <section aria-label={t('报价资料','Quotation evidence')}>
 <p>{t('以下金额与条件直接来自报价记录；不代表预订确认。','Amounts and conditions come directly from the quotation record; no booking is confirmed.')}</p>
 {r?.party_context?.query_scope==='reference'&&<p role="note"><strong>{t('独立条件示例，并非您的同行组合报价，也不能作为您这组的成人或儿童分项价。','Separate illustrative scenario, not a quote or an adult/child component price for your party.')}</strong></p>}
 {closed&&<p role="status"><strong>{r.departure_check.departure} · {t('这条线路当天不开团','This tour does not operate on this date')}</strong></p>}
 {!count&&!closed&&<p role="status"><strong>{t('尚无适用报价','No applicable quotation yet')}</strong> · {t('不能据此确定成人、儿童等分项金额；仍可继续核实行程及费用。','No adult, child or other component amount has been established by this result. Itinerary and pricing enquiries can continue.')}</p>}
 {r?.offers?.map((o:any)=><section key={o.offer_id}>
 <h4>{o.reference_only?t('有条件团费参考','Conditional fare reference'):t('指定日期团费','Fare for the queried date')}</h4>
 <p>{group(o.group_type)}</p>
 <p><strong>{o.currency} {o.amount}</strong> / {unit(o.unit)} · {t('团费合计','Fare total')} {o.currency} {o.total}</p>
 <p>{t('查询人数','Queried party')}: {o.party_size} · {t('儿童人数','Children')}: {o.children}</p>
 <DepartureDates offer={o} language={language}/>
 <p>{t('资料日期范围','Recorded validity')}: {o.valid_from} – {o.valid_until}</p>
 {!!o.eligibility?.weekday_names?.length&&<p>{t('参考出发日','Scheduled weekdays')}: {o.eligibility.weekday_names.join(', ')}</p>}
 {!!o.eligibility?.minimum_notice_days&&<p>{t('此价格提前天数','Notice days for this fare')}: {o.eligibility.minimum_notice_days}</p>}
 {!!o.eligibility?.excluded_dates?.length&&<details><summary>{t('不适用日期','Excluded dates')}</summary><p>{o.eligibility.excluded_dates.join(', ')}</p></details>}
 </section>)}
 {r?.references?.map((o:any)=><section key={o.offer_id} aria-label={t('待确认参考价','Unconfirmed reference fare')}>
 <h4>{t('参考价 · 适用条件尚未全部确认','Reference fare · applicability requires confirmation')}</h4>
 <p><strong>{o.currency} {o.amount}</strong> / {unit(o.unit)} · {t('按查询人数估算团费','Illustrative fare total for queried party')} {o.currency} {o.reference_total}</p>
 <p>{t('查询人数','Queried party')}: {o.party_size} · {t('儿童人数','Children')}: {o.children}</p>
 <p>{o.validity_state==='year_unconfirmed'?t('有效年份未注明','Validity year unconfirmed'):`${t('资料日期范围','Recorded validity')}: ${o.valid_from} – ${o.valid_until}`}{!!o.months?.length&&` · ${t('月份','Months')}: ${o.months.join(', ')}`}</p>
 <DepartureDates offer={o} language={language}/>
 <p>{t('原始适用说明','Source terms (original wording)')}: {o.description}</p>
 <p>{t('不适用条件','Exclusions (original wording)')}: {o.excluded_conditions.join('；')}</p>
 <p>{t('待核实','Unconfirmed (original wording)')}: {o.unconfirmed_conditions.join('；')}</p>
 </section>)}
 {[...(r?.conditional_offers||[]),...(r?.conditional_references||[])].map((o:any)=><ConditionalFare key={o.offer_id} offer={o} language={language}/>)}
 {r?.customer_prerequisites?.map((p:any)=><section key={p.token}><h4>{t('报价前需说明并确认','Conditions to discuss before quoting')}</h4><p>{p.description}</p><p>{t('此方案尚未返回金额，也不代表名额已确认。','No amount has been returned for this option, and availability is not confirmed.')}</p></section>)}
 {r?.fare_coverage&&<section>
 <h4>{t('产品费用范围 · 以适用条件为准','Product coverage · subject to applicable terms')}</h4>
 {['included','excluded'].map(k=>{
   const item=r.fare_coverage[k];
   const rows=item?.state==='documented'?item.facts.filter((f:any)=>f.status==='approved'&&f.audience==='customer'&&typeof f.value==='string'):[];
   return <div key={k}><strong>{k==='included'?t('包含','Included'):t('不含','Excluded')}</strong>
    {rows.map((f:any)=><div key={f.id}>{f.value}
     {!!f.qualifying_facts?.length&&<small> · {t('需核对适用条件','Subject to eligibility checks')}</small>}
    </div>)}
    {(!rows.length||rows.length!==item?.facts?.length)&&<p>{t('部分或全部项目待核实','Coverage requires clarification')}</p>}
   </div>;
 })}
 </section>}
 {!!r?.financial_terms?.length&&<section><h4>{t('适用条件和附加费 · 不自动加到团费','Conditions and supplements · not automatically added to the fare')}</h4>
 {r.financial_terms.map((f:any)=><section key={f.id}>
 <p>{f.description}</p>
 {f.conditions?.map((c:string,i:number)=><p key={i}>{c}</p>)}
 {(f.valid_from||f.valid_until)&&<p>{f.valid_from||'…'} – {f.valid_until||'…'}</p>}
 {f.amount!=null&&<p>{t('符合上述条件时','When these conditions apply')} · {f.currency} {f.amount} / {unit(f.unit)}</p>}
 </section>)}</section>}
 {r?.supplement_scenarios&&<section aria-label={t('所选附加费用试算','Selected charge scenario')}>
 <h4>{t('团费加所选附加费用 · 条件试算','Fare plus selected charges · conditional calculation')}</h4>
 {r.supplement_scenarios.calculations.map((c:any)=><section key={c.offer_id}>
 <p>{t('团费','Fare')}: {c.currency} {c.fare_total}</p>
 {c.selected_charges.map((i:any)=><p key={i.term_id}>{i.description} · {i.currency} {i.unit_amount} × {i.quantity} ({unit(i.unit)}) = {i.amount}</p>)}
 <p><strong>{t('以上所列合计','Total of listed items')}: {c.currency} {c.fare_plus_selected_charges}</strong></p>
 <p>{t('试算适用日期','Scenario dates')}: {c.date_scope.start} – {c.date_scope.end}</p>
 </section>)}
 {!r.supplement_scenarios.calculations.length&&<p>{t('条件或价格资料不足，尚未计算附加费用合计。','Conditions or pricing records are incomplete; no combined charge total is calculated.')}</p>}
 <p>{t('这只是所选条件下的计算，不代表已订房、已拼房、未选费用可免除或全部旅行支出。','This calculation does not confirm a room, a roommate, a waiver for unselected charges or the full trip cost.')}</p>
 </section>}
 {(r?.financial_terms_pending||!!r?.missing?.length)&&<p>{t('部分费用资料仍待核实，已列团费不代表全部旅行支出。','Some pricing data remains unconfirmed; listed fares do not establish the full trip cost.')}</p>}
 <p>{t('仅适用于以上产品与条件，不确认团位、房间、机位或预订。','Applies only to the stated product and conditions; tour places, rooms, flights and bookings remain unconfirmed.')}</p>
 </section>;
}
