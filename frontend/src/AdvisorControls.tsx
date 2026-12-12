import React,{useState} from 'react';

export function AdvisorControls({session,role,api,onChanged,error}:{session:any,role:string,api:(path:string,method:string,data:any)=>Promise<any>,onChanged:(result:any)=>Promise<void>,error:(v:string)=>void}){
 const [text,setText]=useState(''),[busy,setBusy]=useState(false);
 if(!session)return null;
 const human=!!session.data.handoff,grant=session.data.advisor_followup;
 async function apply(action:string){
  setBusy(true);error('');
  try{const result=await api(`/sessions/${session.id}/operator`,'POST',{action,content:['advisor_reply','advisor_supplement'].includes(action)?text:'',revision:session.revision,request_id:crypto.randomUUID()});setText('');await onChanged(result)}
  catch(e){error(String(e))}finally{setBusy(false)}
 }
 return <section className="panel"><h3>顾问接待演练</h3><p role="status">当前归属：{human?'人工接待':'完整 AI 接待'}{grant?`；仅允许一次跟进评估，时间 ${new Date(grant.due_at).toLocaleString()}`:''}</p>
  {['admin','reviewer'].includes(role)&&<><p>以下操作只记录到演练会话。顾问回复不会发给真实客户；恢复 AI 仅处理最新未回复的问题。</p>
  <button disabled={busy} onClick={()=>void apply('takeover')}>人工接管</button> <button disabled={busy||!human} onClick={()=>void apply('resume_ai')}>恢复完整 AI 接待</button>
  <label>顾问演练回复<textarea disabled={busy} value={text} onChange={e=>setText(e.target.value)} placeholder="输入顾问实际会说的话，再选择接管回复或仅补充"/></label>
  <button disabled={busy||!text.trim()} onClick={()=>void apply('advisor_reply')}>记录顾问回复</button>
  <button disabled={busy||human||!text.trim()} onClick={()=>void apply('advisor_supplement')}>仅补充，AI 继续</button>
  <p>记录顾问回复会进入人工接待；仅补充保留 AI 接待，旧生成结果作废，由 AI 结合已答内容决定继续或等待。</p></>}
 </section>
}
