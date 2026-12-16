import React from 'react';

const groupName=(v:string)=>({shared:'拼团',private:'独立成团',custom:'定制团'} as Record<string,string>)[v]||'团型待确认';
const inputName=(v:string)=>({party_size:'同行人数',children:'儿童人数及适用价格',group_type:'团型',departure_date:'出发日期'} as Record<string,string>)[v]||'其他适用条件';

type FareDates = {
 departure?:string|null;
 requested_departure?:string|null;
 eligible_departure_dates?:string[];
};

export function DepartureDates({offer,language}:{offer:FareDates,language:'zh'|'en'}){
 const en=language==='en';
 const dates=offer.eligible_departure_dates;
 if(dates?.length)return <p>
  <strong>{en?'Matching departure dates for this fare':'查询范围内符合此价格的出发日'}</strong>
  {en?': ':'：'}{dates.join(en?', ':'、')}
  {en?'. Departure and availability are unconfirmed.':'。实际成团和余位待确认。'}
 </p>;
 if(offer.departure)return <p>{en?'Queried departure date: ':'查询出发日：'}{offer.departure}</p>;
 if(offer.requested_departure)return <p>
  {en?'Requested date (fare applicability unconfirmed): ':'查询日期（是否适用此参考价待核实）：'}{offer.requested_departure}
 </p>;
 return <p>{en?'Departure undecided':'出发日未定'}</p>;
}

export function ConditionalFare({offer:o,language='zh'}:{offer:any,language?:'zh'|'en'}){
 // An offer can describe a search window even when the guest has not selected a day.
 // The matching dates belong to this fare only. Never infer them from its validity.
 const pending=o.unresolved_customer_inputs?.filter((field:string)=>field!=='departure_date' ||
   !(o.departure||o.requested_departure||o.eligible_departure_dates?.length));
 if(language==='en')return <section aria-label="Conditional fare">
  <h4>Conditional reference fare</h4>
  <p><strong>{o.currency} {o.amount}</strong> / {o.unit}</p>
  <p>Party range: {o.applies_when?.party_min}–{o.applies_when?.party_max}. Group type: {o.applies_when?.group_type}. Children in this scenario: {o.applies_when?.children??'unknown'}. These are offer conditions, not confirmed customer needs.</p>
  <DepartureDates offer={o} language={language}/>
  <p>{o.validity_state==='year_unconfirmed'?'Validity year unconfirmed':`Recorded validity: ${o.valid_from||'unknown'} – ${o.valid_until||'unknown'}`}</p>
  {o.scenario_total?<p>Illustrative fare only: {o.scenario_total.currency} {o.scenario_total.amount} for {o.scenario_total.party_size} people, {o.scenario_total.children} children, {o.scenario_total.group_type}. Not a confirmed customer total.</p>:<p>No customer total calculated.</p>}
  {o.description&&<p>Source terms (original wording): {o.description}</p>}
  {!!pending?.length&&<p>Some customer conditions remain undecided.</p>}
  {!!o.excluded_conditions?.length&&<p>Exclusions (original wording): {o.excluded_conditions.join('; ')}</p>}
  {!!o.unconfirmed_conditions?.length&&<p>Unconfirmed (original wording): {o.unconfirmed_conditions.join('; ')}</p>}
  {o.eligibility&&<details><summary>Fare date conditions</summary>
   <p>Scheduled weekdays: {o.eligibility.weekday_names?.join(', ')||'not specified'}</p>
   <p>Notice days for this fare: {o.eligibility.minimum_notice_days}. This is not a universal permit deadline.</p>
   <p>Excluded dates: {o.eligibility.excluded_dates?.join(', ')||'none listed'}</p>
  </details>}
  <p>Unknown extras, availability and bookings are not confirmed by this reference.</p>
 </section>;
 const a=o.applies_when||{};
 const party=a.party_min===a.party_max?`${a.party_min}人`:`${a.party_min}–${a.party_max}人`;
 return <section aria-label="有条件报价">
  <h4>有条件参考价 · {groupName(a.group_type)}</h4>
  <p><strong>{o.currency} {o.amount}</strong> / {o.unit==='person'?'人':o.unit==='group'?'团':o.unit}</p>
  <p>适用人数：{party}；此方案儿童人数：{a.children==null?'未确认':a.children}。以上是价格适用条件，不代表客户已经确认。</p>
  <DepartureDates offer={o} language={language}/>
  <p>{o.validity_state==='year_unconfirmed'?'资料未注明有效年份':`资料日期范围：${o.valid_from||'未注明'} 至 ${o.valid_until||'未注明'}`}</p>
  {o.scenario_total?<p>仅按 {o.scenario_total.party_size} 人、{groupName(o.scenario_total.group_type)}、儿童 {o.scenario_total.children} 人的假设试算团费：<strong>{o.scenario_total.currency} {o.scenario_total.amount}</strong>。不是已确认客户总价。</p>:<p>未按客户人数计算总价。</p>}
  {!!pending?.length&&<p>客户条件尚未确认：{pending.map(inputName).join('、')}。</p>}
  {!!o.unconfirmed_conditions?.length&&<p>报价待核实：{o.unconfirmed_conditions.join('；')}</p>}
  {!!o.excluded_conditions?.length&&<p>不适用条件：{o.excluded_conditions.join('；')}</p>}
  {o.eligibility&&<details><summary>查看价格适用日期条件</summary>
   {!!o.eligibility.weekday_names?.length&&<p>排期：{o.eligibility.weekday_names.join('、')}，不是已确认出团。</p>}
   {o.eligibility.minimum_notice_days!=null&&<p>该价格提前条件：{o.eligibility.minimum_notice_days}天；不是统一入藏函办理期限。</p>}
   {!!o.eligibility.excluded_dates?.length&&<p>不适用日期：{o.eligibility.excluded_dates.join('、')}</p>}
  </details>}
  <p>仅为此人数、团型和日期条件下的团费；未确认的附加费用、团位和预订不包含在上述结论内。</p>
 </section>;
}
