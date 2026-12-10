import React from 'react';

export function FollowupPolicyEditor({value,onChange}:{value:any,onChange:(v:any)=>void}){
 const policy=value||{};
 const set=(key:string,v:any)=>onChange({...policy,[key]:v});
 return <fieldset><legend>跟进时间与边界</legend>
  <p>AI 根据对话决定是否安排跟进。这里设置的是评估时机；到期后仍可选择等待。修改草稿并发布新版本后生效。</p>
  <label className="check"><input type="checkbox" checked={!!policy.daily_followups} onChange={e=>set('daily_followups',e.target.checked?1:0)}/>允许主动跟进（每天最多一次）</label>
  <label className="check"><input type="checkbox" checked={policy.silence_evaluation_enabled??false} onChange={e=>set('silence_evaluation_enabled',e.target.checked)}/>答复客户后自动安排一次沉默评估</label>
  <p>自动安排的是评估机会。客户仍未回复时，AI 可分享相关新内容、轻问一句或继续等待；不会强制索取联系方式。客户新消息和人工接管会使旧评估失效。</p>
  <label className="check"><input type="checkbox" checked={policy.stop_followups_after_contact_added??false} onChange={e=>set('stop_followups_after_contact_added',e.target.checked)}/>客户表示已加私讯后停止主动跟进（仍可回答新问题）</label>
  <label>答复完成后延迟（分钟）<input type="number" min="1" max="1440" value={policy.followup_reply_delay_minutes??5} onChange={e=>set('followup_reply_delay_minutes',Number(e.target.value))}/></label>
  <label>参考介绍等待（分钟）<input type="number" min="1" max="1440" value={policy.followup_alternative_delay_minutes??60} onChange={e=>set('followup_alternative_delay_minutes',Number(e.target.value))}/></label>
  <label>每日评估时间<input type="time" value={policy.followup_daily_at??'20:00'} onChange={e=>set('followup_daily_at',e.target.value)}/></label>
  <label className="check"><input type="checkbox" checked={policy.advisor_followup_enabled??true} onChange={e=>set('advisor_followup_enabled',e.target.checked)}/>顾问回复后允许一次轻量跟进评估</label>
  <label>顾问回复后等待（分钟）<input type="number" min="1" max="1440" value={policy.advisor_followup_delay_minutes??30} onChange={e=>set('advisor_followup_delay_minutes',Number(e.target.value))}/></label>
  <label>最后客户消息后的有效天数<input type="number" min="1" max="365" value={policy.followup_horizon_days??7} onChange={e=>set('followup_horizon_days',Number(e.target.value))}/></label>
  <label>业务时区<input value={policy.timezone??'Asia/Taipei'} onChange={e=>set('timezone',e.target.value)}/></label>
  <label>夜间暂停开始（小时）<input type="number" min="0" max="23" value={policy.quiet_start??1} onChange={e=>set('quiet_start',Number(e.target.value))}/></label>
  <label>夜间暂停结束（小时）<input type="number" min="0" max="23" value={policy.quiet_end??7} onChange={e=>set('quiet_end',Number(e.target.value))}/></label>
  <p>开始与结束相同表示不设夜间暂停。客户新消息、拒联或人工接管会使不适用的旧安排失效；这些设置不代表渠道保证可发送。</p>
 </fieldset>
}
