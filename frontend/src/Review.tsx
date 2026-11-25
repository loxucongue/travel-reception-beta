import React,{useState} from 'react';
const api=async(p:string,data?:unknown)=>{const r=await fetch('/__reception_beta/api'+p,{method:'POST',headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)});const b=await r.json();if(!r.ok)throw Error(typeof b.detail==='string'?b.detail:JSON.stringify(b.detail));return b};
export function CaseReview({doc,error,onUpdate}:{doc:any,error:(s:string)=>void,onUpdate:(d:any)=>void}){
 const [index,setIndex]=useState(0),[reason,setReason]=useState(''),[acceptable,setAcceptable]=useState(false),[critical,setCritical]=useState(false),[busy,setBusy]=useState(false);
 const cases=doc.data.cases||[],item=cases[index];
 if(!item)return null;
 return <section><h3>逐例复核自动评审</h3><p>模型评审可能误判。请依据完整原话及工具记录填写判断和理由；原评分保留，复核有审计记录。运行失败或缺失回复不能直接改为通过。</p>
 <label>场景<select aria-label="复核场景" value={index} onChange={e=>{setIndex(Number(e.target.value));setReason('')}}>{cases.map((c:any,i:number)=><option key={i} value={i}>{c.case_id} · 第{c.repeat+1}次</option>)}</select></label>
 <details><summary>原始对话、工具和自动评审</summary><pre>{JSON.stringify(item,null,2)}</pre></details>
 {item.human_assessment&&<p>已复核：{item.human_assessment.reason}</p>}
 <label className="check"><input type="checkbox" checked={acceptable} onChange={e=>setAcceptable(e.target.checked)}/>业务可接受</label>
 <label className="check"><input type="checkbox" checked={critical} onChange={e=>setCritical(e.target.checked)}/>存在关键错误</label>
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
 const path=doc.kind==='knowledge'?`/knowledge/${doc.id}/approve`:doc.kind==='evaluation'?`/evaluations/${doc.id}/approve`:doc.kind==='candidate'?`/candidates/${doc.id}/approve`:null;
 if(!path)return null;
 return <div><p>请核对完整来源、适用范围及失败项。结构检查通过不代表业务效果通过。</p><button disabled={busy} onClick={async()=>{setBusy(true);try{await api(path);setNotice('审核已记录。');await refresh()}catch(e){error(String(e))}finally{setBusy(false)}}}>确认已核对，批准此项</button>{notice&&<p>{notice}</p>}</div>
}
