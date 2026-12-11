import React from 'react';

type DatePart={year?:number|null,month?:number|null,day?:number|null};
const meaningNames:Record<string,string>={departure:'出发',arrival:'抵达',return:'回程',local_service:'当地行程',holiday:'整段假期',unspecified:'日期含义未确认'};
const stateNames:Record<string,string>={known:'客户已说明',undecided:'尚未确定',declined:'暂不提供',inferred:'推测，待客户确认',unknown:'尚无记录'};
function dateText(d:DatePart){
 return `${d.year==null?'年份未定':d.year+'年'}${d.month==null?'月份未定':d.month+'月'}${d.day==null?'日期未定':d.day+'日'}`;
}
export function TripTiming({claim}:{claim:any}){
 if(!claim)return <span>尚无记录</span>;
 const v=claim.value;
 if(!v||!Array.isArray(v.alternatives))return <span>{stateNames[claim.state]||'待确认'}</span>;
 const dates=v.alternatives.map(dateText);
 const when=v.relation==='window'?dates.join(' 至 '):v.relation==='not_after'?`最晚 ${dates[0]}`:v.relation==='not_before'?`最早 ${dates[0]}`:v.relation==='approximate'?`约 ${dates[0]}`:dates.join(' 或 ');
 return <span>{v.place?`${v.place} · `:''}{meaningNames[v.meaning]||'日期含义未确认'}：{when}（{stateNames[claim.state]||'待确认'}）</span>;
}
