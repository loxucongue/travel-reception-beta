import React,{useEffect,useState} from 'react';
export function CandidateComparison({id}:{id:string}){
 const [view,setView]=useState<any>(null),[error,setError]=useState('');
 useEffect(()=>{let active=true;fetch('/__reception_beta/api/candidates/'+id+'/comparison').then(async r=>{const v=await r.json();if(!r.ok)throw Error(typeof v.detail==='string'?v.detail:'无法读取对照');if(active)setView(v)}).catch(e=>{if(active)setError(String(e))});return()=>{active=false}},[id]);
 if(error)return <p role="alert">{error}</p>;if(!view)return <p>正在读取冻结来源…</p>;
 return <section><h3>候选修改前后对照</h3><p>这是当前已保存候选的对照。编辑内容需保存为新候选后再核对；此页不代表已批准或效果通过。</p>
 <p>操作：{({replace_selected_facts:'替换所选整条事实',add_fact:'新增产品事实',add_global_skill:'新增全局沟通方法',add_scoped_method:'新增限定范围案例',investigation_only:'开发调查，不修改接待资料'} as Record<string,string>)[view.operation]}</p>
 {view.products.map((p:any)=><article key={p.id}><h4>{p.names.zh||p.names.en||p.id}</h4>{p.replaced_facts.map((f:any)=><fieldset key={f.id}><legend>将被替换的完整原事实</legend><p style={{whiteSpace:'pre-wrap'}}>{typeof f.value==='string'?f.value:JSON.stringify(f.value)}</p><p>有效期：{f.valid_from||'未指定'} 至 {f.valid_until||'未指定'}；可见性：{f.audience}</p><details><summary>适用范围及来源</summary><pre>{JSON.stringify({scope:f.scope,evidence:f.evidence},null,2)}</pre></details></fieldset>)}<p>其他保留事实：{p.retained_fact_ids.length}条</p></article>)}
 <h4>拟写入内容</h4><p style={{whiteSpace:'pre-wrap'}}>{view.proposed_text}</p>
 {view.operation==='add_global_skill'&&<><p>全局方法会提供给下列所有服务模式，请核对是否擅自改变联系策略。</p>{Object.entries(view.service_modes).map(([id,m]:any)=><p key={id}>{m.name}：{m.proactive_contact?'允许适时主动邀请联系方式':'不主动引导换平台'}</p>)}<details><summary>原有沟通方法</summary><pre>{JSON.stringify(view.existing_skills,null,2)}</pre></details></>}
 <p>待解决依据：{view.uncertainties.join('；')||'候选未列出；不代表事实已确认'}</p><p>评测观察项：{view.review_notes.join('；')||'未列出'}</p>
 <small>冻结版本：{view.base_digest}</small></section>
}
