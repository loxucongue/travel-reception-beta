import React,{useState} from 'react';
const api=async(p:string)=>{const r=await fetch('/__reception_beta/api'+p,{method:'POST',headers:{'Content-Type':'application/json'}});const b=await r.json();if(!r.ok)throw Error(typeof b.detail==='string'?b.detail:JSON.stringify(b.detail));return b};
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
