import React,{useEffect,useState} from 'react';
export function CandidateComparison({id}:{id:string}){
 const [view,setView]=useState<any>(null),[error,setError]=useState('');
 useEffect(()=>{let active=true;fetch('/__reception_beta/api/candidates/'+id+'/comparison').then(async r=>{const v=await r.json();if(!r.ok)throw Error(typeof v.detail==='string'?v.detail:'无法读取对照');if(active)setView(v)}).catch(e=>{if(active)setError(String(e))});return()=>{active=false}},[id]);
 if(error)return <p role="alert">{error}</p>;if(!view)return <p>正在读取冻结来源…</p>;
 return <section><h3>候选修改前后对照</h3><p>这是当前已保存候选的对照。编辑内容需保存为新候选后再核对；此页不代表已批准或效果通过。</p>
 <p>操作：{({replace_selected_facts:'替换所选整条事实',add_fact:'新增产品事实',replace_methods:'替换或合并已有方法',retire_methods:'退役已有方法',add_scoped_method:'新增限定范围方法或案例',investigation_only:'开发调查，不修改接待资料'} as Record<string,string>)[view.operation]}</p>
 {view.products.map((p:any)=><article key={p.id}><h4>{p.names.zh||p.names.en||p.id}</h4>{p.replaced_facts.map((f:any)=><fieldset key={f.id}><legend>将被替换的完整原事实</legend><p style={{whiteSpace:'pre-wrap'}}>{typeof f.value==='string'?f.value:JSON.stringify(f.value)}</p><p>有效期：{f.valid_from||'未指定'} 至 {f.valid_until||'未指定'}；可见性：{f.audience}</p><details><summary>适用范围及来源</summary><pre>{JSON.stringify({scope:f.scope,evidence:f.evidence},null,2)}</pre></details></fieldset>)}<p>其他保留事实：{p.retained_fact_ids.length}条</p>
 {p.affected_introductions.length>0&&<section><h5>将同步更新的线路介绍</h5><p>仅替换引用此事实的文字，图片与展示顺序保持不变；旧版本和已经展示的记录不重写。</p>{p.affected_introductions.map((intro:any)=><fieldset key={intro.id}><legend>关联图文介绍</legend><p>涉及第 {intro.items.map((item:any)=>item.position).join('、')} 项；状态：{({approved:'已启用',imported:'待审核',conflict:'存在冲突',retired:'已停用'} as Record<string,string>)[intro.status]}；服务模式：{intro.service_modes.map((m:string)=>view.service_modes[m]?.name||m).join('、')||'全部适用模式'}</p></fieldset>)}</section>}
 </article>)}
 {Object.entries(view.method_changes?.replaced||{}).map(([id,m]:any)=><fieldset key={id}><legend>{m.target_kind==='base_skill'?'本模式将替换的基础方法（其他模式保留）':'将退役的方法'}：{m.summary}</legend><p style={{whiteSpace:'pre-wrap'}}>{m.instructions}</p><p>产品：{m.entity_ids.join('、')||'不限定产品'}；服务模式：{m.service_modes.join('、')}</p></fieldset>)}
 <h4>{view.operation==='retire_methods'?'退役说明（不新增方法）':'拟写入内容'}</h4><p style={{whiteSpace:'pre-wrap'}}>{view.proposed_text}</p>
 {view.operation==='add_scoped_method'&&<><p>此候选仅适用于标注会话的服务模式；更换回复语言不改变这个范围。</p>{Object.entries(view.service_modes).map(([id,m]:any)=><p key={id}>{m.name}：{m.proactive_contact?'允许适时主动邀请联系方式':'不主动引导换平台'}</p>)}<details><summary>原有沟通方法</summary><pre>{JSON.stringify(view.existing_skills,null,2)}</pre></details></>}
 <p>待解决依据：{view.uncertainties.join('；')||'候选未列出；不代表事实已确认'}</p><p>评测观察项：{view.review_notes.join('；')||'未列出'}</p>
 {view.evidence&&<section><h4>当时实际发生了什么</h4><p>以下是冻结证据，不是模型归因结论。后续消息不作为当时已经知道的信息。</p>
 <details><summary>业务反馈</summary><pre>{JSON.stringify(view.evidence.operator_feedback,null,2)}</pre></details>
 <h4>被标注的原回复</h4><p style={{whiteSpace:'pre-wrap'}}>{view.evidence.target_response.data.content}</p>
 <details><summary>此前对话、工具调用与状态变更</summary>{view.evidence.preceding_events.map((e:any)=><article key={e.id}><strong>{e.kind} · {e.id}</strong>{e.kind==='message'?<p style={{whiteSpace:'pre-wrap'}}>{e.data.role}：{e.data.content}</p>:<pre>{JSON.stringify(e.data,null,2)}</pre>}</article>)}</details>
 <details><summary>当时选定产品的配置原文</summary><pre>{JSON.stringify(view.evidence.product_records,null,2)}</pre></details>
 <p>排除的后续事件：{view.evidence.evidence_boundary.later_events_excluded}条。未选产品或未记录工具，不等于资料不存在或某个模块必然出错。</p></section>}
 <small>冻结版本：{view.base_digest}</small></section>
}
