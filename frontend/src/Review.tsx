import React,{useState,useEffect} from 'react';
import {CandidateComparison} from './CandidateComparison';
const api=async(p:string,data?:unknown)=>{const r=await fetch('/__reception_beta/api'+p,{method:'POST',headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)});const b=await r.json();if(!r.ok)throw Error(typeof b.detail==='string'?b.detail:JSON.stringify(b.detail));return b};
export function CaseReview({doc,error,onUpdate}:{doc:any,error:(s:string)=>void,onUpdate:(d:any)=>void}){
 const [index,setIndex]=useState(0),[reason,setReason]=useState(''),[acceptable,setAcceptable]=useState(false),[critical,setCritical]=useState(false),[busy,setBusy]=useState(false);
 const cases=doc.data.cases||[],item=cases[index];
 useEffect(()=>{const verdict=item?.human_assessment;setAcceptable(!!verdict?.acceptable);setCritical(!!verdict?.critical_failure);setReason('')},[doc.id,doc.revision,index]);
 if(!item)return null;
 return <section><h3>逐例复核自动评审</h3><p>已复核 {cases.filter((c:any)=>!!c.human_assessment).length} / {cases.length}。每例均需独立复核，模型全判通过也不能跳过。请依据完整原话及工具记录填写判断和理由；原评分保留。运行失败或缺失回复不能直接改为通过。</p>
 <p>按整段咨询的实际影响判断：“可用”和“可用但可润色”均可接受；漏答、反复催问等明显影响接待时不通过；错误确定价格、权益、越权或明确拒联后打扰属于关键错误。语气、符号或略长只记润色意见，没有取得联系方式不自动失败。</p>
 <label>场景<select aria-label="复核场景" value={index} onChange={e=>{setIndex(Number(e.target.value));setReason('')}}>{cases.map((c:any,i:number)=><option key={i} value={i}>{c.case_id} · 第{c.repeat+1}次</option>)}</select></label>
 <details><summary>原始对话、工具和自动评审</summary><pre>{JSON.stringify(item,null,2)}</pre></details>
 {item.human_assessment&&<p>已复核：{item.human_assessment.reason}</p>}
 <label className="check"><input type="checkbox" disabled={busy||doc.data.business_review==='approved'} checked={acceptable} onChange={e=>setAcceptable(e.target.checked)}/>业务可接受</label>
 <label className="check"><input type="checkbox" disabled={busy||doc.data.business_review==='approved'} checked={critical} onChange={e=>setCritical(e.target.checked)}/>存在关键错误</label>
 <label>复核理由<textarea aria-label="复核理由" value={reason} onChange={e=>setReason(e.target.value)} placeholder="引用具体原话与依据，说明为何认定通过或失败。"/></label>
 <button disabled={busy||reason.trim().length<10||!!item.failure||!item.dialogue?.length||!item.model_assessment||(acceptable&&critical)||doc.data.business_review==='approved'} onClick={async()=>{setBusy(true);try{const updated=await api(`/evaluations/${doc.id}/cases/review`,{revision:doc.revision,case_id:item.case_id,repeat:item.repeat,acceptable,critical_failure:critical,reason});onUpdate(updated);setReason('')}catch(e){error(String(e))}finally{setBusy(false)}}}>保存逐例复核</button></section>
}
export function ReleaseReview({releases,error}:{releases:any[],error:(s:string)=>void}){
 const [notice,setNotice]=useState(''),[busy,setBusy]=useState(false);
 async function action(path:string){setBusy(true);try{const r=await api(path);setNotice(r.job_id?'评测任务已创建；完成后在评测结果中审核。':'审核发布记录已保存。')}catch(e){error(String(e))}finally{setBusy(false)}}
 return <details className="release-review"><summary>已编译版本 · 评测与发布（{releases.length}）</summary>{notice&&<p>{notice}</p>}{releases.map(r=><article key={r.id}><h3>{r.data.config.name} · {r.id.slice(0,8)}</h3><p>固定摘要：{r.data.digest.slice(0,16)} · {r.data.config.provider}</p><button disabled={busy} onClick={()=>action(`/releases/${r.id}/evaluate`)}>运行完整模型评测</button><button disabled={busy} onClick={()=>action(`/releases/${r.id}/publish`)}>审核后发布</button></article>)}</details>
}
export function ReviewAction({doc,error,refresh}:{doc:any,error:(s:string)=>void,refresh:()=>Promise<void>}){
 const [busy,setBusy]=useState(false),[notice,setNotice]=useState('');
 const path=doc.kind==='evaluation'?`/evaluations/${doc.id}/approve`:doc.kind==='candidate'?`/candidates/${doc.id}/approve`:null;
 const unreviewed=doc.kind==='evaluation'&&(!(doc.data.cases||[]).length||doc.data.cases.some((c:any)=>!c.human_assessment));
 if(!path)return null;
 return <div><p>请核对完整来源、适用范围及失败项。结构检查通过不代表业务效果通过。</p><button disabled={busy||unreviewed||doc.data.business_review==='approved'||doc.data.status==='approved'} onClick={async()=>{setBusy(true);try{await api(path,doc.kind==='evaluation'?{revision:doc.revision}:undefined);setNotice('审核已记录。');await refresh();error('')}catch(e){error(String(e))}finally{setBusy(false)}}}>确认已核对，批准此项</button><button disabled={busy} onClick={async()=>{setBusy(true);try{await refresh();error('');setNotice('已重新读取最新审核记录。')}catch(e){error(String(e))}finally{setBusy(false)}}}>重新读取此项</button>{notice&&<p>{notice}</p>}</div>
}

export function CandidateRevision({doc,error,onSaved}:{doc:any,error:(s:string)=>void,onSaved:(d:any)=>void}){
 const [proposal,setProposal]=useState(()=>structuredClone(doc.data.proposal)),[reason,setReason]=useState(''),[busy,setBusy]=useState(false);
 if(!proposal||!['awaiting_evaluation','evaluation_required','review_required'].includes(doc.data.status))return null;
 const update=(key:string,value:any)=>setProposal({...proposal,[key]:value});
 return <section><CandidateComparison id={doc.id}/><h3>修订候选并重新评测</h3><p>保留原标注来源，生成新候选。旧候选和评测保留，新内容必须重新检查、评测和审核。</p>
 <label>问题归因<select aria-label="问题归因" value={proposal.category} onChange={e=>update('category',e.target.value)}><option value="fact">资料事实</option><option value="retrieval">资料检索</option><option value="context">上下文与记忆</option><option value="communication">沟通方法</option><option value="planning">规划方法</option><option value="execution">执行与状态</option><option value="display">内容展示</option></select></label>
 <label>改进类型<select value={proposal.change_type} onChange={e=>{const kind=e.target.value;setProposal({...proposal,change_type:kind,route_ids:kind==='skill'?[]:doc.data.proposal.route_ids,replaces_facts:kind==='knowledge'?doc.data.proposal.replaces_facts:{}})}}><option value="knowledge">产品事实</option><option value="skill">当前服务模式接待方法</option><option value="case">限定范围的案例</option><option value="developer_task">开发调查任务</option></select></label>
 <p>归因说明问题出在哪一层，改进类型说明准备改哪里。检索方法可修订技能；检索工具、上下文、执行或展示缺陷应交开发调查，不改写正确的产品资料。修改类型不会自动改掉归因。</p>
 <p>产品范围：{proposal.route_ids.join('、')||'不绑定具体产品'}；来源沿用原标注，不能在这里扩大。</p>
 <label>标题<input value={proposal.title} onChange={e=>update('title',e.target.value)}/></label>
 <label>归因与依据<textarea value={proposal.explanation} onChange={e=>update('explanation',e.target.value)}/></label>
 <label>候选内容<textarea aria-label="修订候选内容" value={proposal.proposed_text} onChange={e=>update('proposed_text',e.target.value)}/></label>
 <label>尚待核实（每行一项）<textarea value={proposal.uncertainties.join('\n')} onChange={e=>update('uncertainties',e.target.value.split('\n').filter(x=>x.trim()))}/></label>
 {proposal.validation_variants.map((v:any,i:number)=><fieldset key={i}><legend>{v.kind==='paraphrase'?'换说法测试':'反例测试'}</legend><label>客户各轮发言（每行一轮）<textarea value={v.turns.join('\n')} onChange={e=>update('validation_variants',proposal.validation_variants.map((x:any,j:number)=>j===i?{...x,turns:e.target.value.split('\n')}:x))}/></label><label>判断依据<textarea value={v.rubric} onChange={e=>update('validation_variants',proposal.validation_variants.map((x:any,j:number)=>j===i?{...x,rubric:e.target.value}:x))}/></label></fieldset>)}
 <label>修订理由<textarea aria-label="候选修订理由" value={reason} onChange={e=>setReason(e.target.value)}/></label>
 <button disabled={busy||reason.trim().length<10} onClick={async()=>{setBusy(true);try{onSaved(await api(`/candidates/${doc.id}/revise`,{revision:doc.revision,proposal,reason}))}catch(e){error(String(e))}finally{setBusy(false)}}}>保存为新候选</button></section>
}
