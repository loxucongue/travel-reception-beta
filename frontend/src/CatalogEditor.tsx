import React,{useEffect,useState} from 'react';
import {MaterialReview} from './MaterialReview';
import {PriceTermsEditor} from './PriceTermsEditor';
import {ReferencePriceEditor} from './ReferencePriceEditor';
import {PricePrerequisiteEditor} from './PricePrerequisiteEditor';
import {ModuleDetails} from './ModuleDetails';
const kindName=(value:string)=>({destination:'目的地',experience:'景点／体验',module:'行程模块',route:'标准线路',knowledge:'服务知识'} as Record<string,string>)[value]||value;
const statusName=(value:string)=>({imported:'待审核',approved:'已批准',conflict:'有冲突',retired:'已停用'} as Record<string,string>)[value]||value;
async function api(path:string,method='GET',data?:unknown){
 const r=await fetch('/__reception_beta/api'+path,{method,headers:{'Content-Type':'application/json'},body:data===undefined?undefined:JSON.stringify(data)});
 const b=await r.json();if(!r.ok)throw Error(typeof b.detail==='string'?b.detail:JSON.stringify(b.detail));return b;
}
export function CatalogEditor({role,error}:{role:string,error:(s:string)=>void}){
 const [catalogs,setCatalogs]=useState<any[]>([]),[selected,setSelected]=useState<any>(null),[entityId,setEntityId]=useState(''),[busy,setBusy]=useState(false),[dirty,setDirty]=useState(false),[reviewNote,setReviewNote]=useState('');
 const writable=role==='admin'||role==='reviewer';
 useEffect(()=>{api('/domain/catalog').then(setCatalogs).catch(e=>error(String(e)))},[]);
 const entity=selected?.data.entities.find((e:any)=>e.id===entityId);
 function assetChange(collection:string,id:string,patch:any){setDirty(true);setSelected({...selected,data:{...selected.data,[collection]:selected.data[collection].map((item:any)=>item.id===id?{...item,...patch}:item)}})}
 async function assetReview(collection:string,id:string,decision:string){if(dirty||!reviewNote.trim()){error('请先保存修改并填写审核依据。');return}setBusy(true);try{const result=await api('/domain/catalog/'+selected.id+'/'+collection+'/'+id+'/review','POST',{revision:selected.revision,decision,note:reviewNote.trim()});setSelected(result);setCatalogs(catalogs.map(c=>c.id===result.id?result:c));setReviewNote('')}catch(e){error(String(e))}finally{setBusy(false)}}
 function change(patch:any){setDirty(true);setSelected({...selected,data:{...selected.data,entities:selected.data.entities.map((e:any)=>e.id===entityId?{...e,...patch,status:'imported'}:e)}})}
 function factChange(index:number,patch:any){change({facts:entity.facts.map((f:any,i:number)=>i===index?{...f,...patch,status:'imported'}:f)})}
 async function save(){setBusy(true);try{const result=await api('/domain/catalog/'+selected.id,'PUT',{revision:selected.revision,data:selected.data});setSelected(result);setDirty(false);setCatalogs(catalogs.map(c=>c.id===result.id?result:c))}catch(e){error(String(e))}finally{setBusy(false)}}
 async function review(decision:string,factId?:string){if(dirty){error('请先保存修改，再审核保存后的版本。');return}if(!reviewNote.trim()){error('请填写审核依据或处理原因。');return}setBusy(true);try{const result=await api('/domain/catalog/'+selected.id+'/review','POST',{revision:selected.revision,entity_id:entityId,fact_id:factId||null,decision,note:reviewNote.trim()});setSelected(result);setCatalogs(catalogs.map(c=>c.id===result.id?result:c));setReviewNote('')}catch(e){error(String(e))}finally{setBusy(false)}}
 return <section className="panel catalog-editor"><h2>产品与服务知识</h2><p>目的地、体验、行程模块、线路与服务知识共用一个目录。修改保存为待审核，不改变已编译版本。产品事实与接待方法分别维护。</p>
 <label>资料目录<select value={selected?.id||''} onChange={e=>{if(dirty){error('请先保存当前目录的修改。');return}setSelected(structuredClone(catalogs.find(c=>c.id===e.target.value)));setEntityId('');setDirty(false);setReviewNote('')}}><option value="">请选择</option>{catalogs.map(c=><option key={c.id} value={c.id}>{c.id.slice(0,8)} · {c.data.entities.length}项 · 修订{c.revision}</option>)}</select></label>
 {selected&&<><label>资料条目<select value={entityId} onChange={e=>{setEntityId(e.target.value);setReviewNote('')}}><option value="">请选择</option>{selected.data.entities.map((e:any)=><option key={e.id} value={e.id}>{e.names.zh||e.names.en||e.id} · {kindName(e.kind)} · {statusName(e.status)}</option>)}</select></label>
 <p>价格方案 {selected.data.prices.length}；素材 {selected.data.materials.length}。报价与图片仍须分别审核。</p></>}
 {entity&&<fieldset disabled={!writable||busy}><legend>{kindName(entity.kind)} · {statusName(entity.status)}</legend>
 <label>中文名称<input value={entity.names.zh||''} onChange={e=>change({names:{...entity.names,zh:e.target.value}})}/></label>
 <label>英文名称<input value={entity.names.en||''} onChange={e=>change({names:{...entity.names,en:e.target.value}})}/></label>
 <label>一句话介绍<textarea value={entity.summary} onChange={e=>change({summary:e.target.value})}/></label>
 {entity.kind==='module'&&<ModuleDetails key={entity.id+':'+selected.revision} catalogId={selected.id} revision={selected.revision} item={entity} disabled={!writable||busy||dirty} onError={error} onSaved={result=>{setSelected(result);setCatalogs(catalogs.map(c=>c.id===result.id?result:c))}}/>}
 <label>别名（逗号分隔）<input value={entity.aliases.join('，')} onChange={e=>change({aliases:e.target.value.split(/[,，]/).map(s=>s.trim()).filter(Boolean)})}/></label>
 <label>体验方向（逗号分隔）<input value={entity.themes.join('，')} onChange={e=>change({themes:e.target.value.split(/[,，]/).map(s=>s.trim()).filter(Boolean)})}/></label>
 <label>审核依据／处理原因<textarea value={reviewNote} onChange={e=>setReviewNote(e.target.value)} placeholder="核对了哪份资料，适用条件是什么；有冲突请说明"/></label>
 <p>先保存修改，再逐条审核事实，最后审核条目。批准资料不会自动发布接待版本。</p>
 {entity.facts.map((f:any,i:number)=><fieldset key={f.id}><legend>{f.key==='service_information'?'服务事实':f.key} · {statusName(f.status)}</legend>
 {typeof f.value==='string'?<label>事实内容<textarea value={f.value} onChange={e=>factChange(i,{value:e.target.value})}/></label>:<p>结构化条件：{JSON.stringify(f.value)}（由专用条件编辑器维护）</p>}
 <label>适用起日<input type="date" value={f.valid_from||''} onChange={e=>factChange(i,{valid_from:e.target.value||null})}/></label>
 <label>适用止日<input type="date" value={f.valid_until||''} onChange={e=>factChange(i,{valid_until:e.target.value||null})}/></label>
 <details><summary>来源依据</summary>{f.evidence.map((v:any,n:number)=><div key={n}><p>{v.source_id} {v.pointer}</p><blockquote>{v.quote||'未提供摘录，审核前请核对原件'}</blockquote><small>SHA256：{v.sha256||'未记录'}</small></div>)}</details>
 <div><button type="button" disabled={dirty||!reviewNote.trim()||f.status==='conflict'||f.status==='retired'} onClick={()=>void review('approved',f.id)}>批准这条事实</button><button type="button" disabled={dirty||!reviewNote.trim()} onClick={()=>void review('conflict',f.id)}>标记冲突</button><button type="button" disabled={dirty||!reviewNote.trim()} onClick={()=>void review('retired',f.id)}>停用这条事实</button></div></fieldset>)}
 {(['prices','materials'] as const).map(collection=><details key={collection}><summary>{collection==='prices'?'关联价格方案':'关联素材'}</summary>{selected.data[collection].filter((item:any)=>collection==='prices'?item.product_id===entityId:item.entity_ids.includes(entityId)).map((item:any)=><fieldset key={item.id}><legend>{item.id} · {item.status}</legend>
 {collection==='prices'?<><p>{item.audience==='internal'?'内部价格（不对客）':'对客价格'} · {item.currency} / {item.unit} · {item.party_min}–{item.party_max}人 · {item.group_type}</p>
 <label>{item.kind==='reference'?'参考单价':'最终单价'}<input value={item.amount} onChange={e=>assetChange(collection,item.id,{amount:e.target.value})}/></label>
 <ReferencePriceEditor item={item} onChange={patch=>assetChange(collection,item.id,patch)}/>
 <label>有效起日<input type="date" value={item.valid_from||''} onChange={e=>assetChange(collection,item.id,{valid_from:e.target.value||null})}/></label><label>有效止日<input type="date" value={item.valid_until||''} onChange={e=>assetChange(collection,item.id,{valid_until:e.target.value||null})}/></label>
 {item.calculation&&<p>计算依据：原价 {item.calculation.base_amount}；调整 {item.calculation.adjustments.map((a:any)=>a.label+' '+a.amount).join('；')}。最终金额须与计算一致。</p>}
 {item.eligibility&&<pre>{JSON.stringify(item.eligibility,null,2)}</pre>}{item.conditions.map((f:any)=><p key={f.id}>{f.key}：{typeof f.value==='string'?f.value:JSON.stringify(f.value)} · {f.status}</p>)}
 {item.kind==='retail'&&<PricePrerequisiteEditor item={item} onChange={patch=>assetChange(collection,item.id,patch)}/>}
 <p>批准整条方案同时确认上述计算、适用条件与报价前确认要求，不代表实时库存可用。</p></>:<><label>图片说明<textarea value={item.caption} onChange={e=>assetChange(collection,item.id,{caption:e.target.value})}/></label><p>地点：{JSON.stringify(item.location.value)} · {item.location.state}；季节：{JSON.stringify(item.season.value)} · {item.season.state}</p><p>文件哈希：{item.sha256}</p></>}
 <details><summary>原始依据</summary>{item.evidence.map((v:any,i:number)=><blockquote key={i}>{v.source_id} {v.pointer}<br/>{v.quote}</blockquote>)}</details>
 {['approved','conflict','retired'].map(decision=><button key={decision} type="button" disabled={dirty||!reviewNote.trim()} onClick={()=>void assetReview(collection,item.id,decision)}>{decision==='approved'?'批准':decision==='conflict'?'标记冲突':'停用'}</button>)}
 {collection==='materials'&&<MaterialReview key={item.id+':'+selected.revision} catalogId={selected.id} revision={selected.revision} item={item} disabled={!writable||busy||dirty} onError={error} onSaved={result=>{setSelected(result);setCatalogs(catalogs.map(c=>c.id===result.id?result:c))}}/>}
 {collection==='prices'&&item.kind!=='reference'&&<PriceTermsEditor key={item.id+':'+selected.revision} catalogId={selected.id} revision={selected.revision} item={item} disabled={!writable||busy||dirty} onError={error} onSaved={result=>{setSelected(result);setCatalogs(catalogs.map(c=>c.id===result.id?result:c))}}/>}
 </fieldset>)}</details>)}
 <details><summary>费用与合同条件（独立审核，不自动计入团费）</summary>{(selected.data.financial_terms||[]).filter((t:any)=>t.product_id===entityId).map((t:any)=><fieldset key={t.id}><legend>{({tip:"小费建议",room_supplement:"房差",optional_charge:"可选费用",refund:"退差",compensation:"合同赔偿",pricing_condition:"计价条件"} as Record<string,string>)[t.kind]} · {({imported:"待审核",approved:"已批准",conflict:"有冲突",retired:"已停用"} as Record<string,string>)[t.status]}</legend>
 <label>项目说明<input value={t.description} onChange={e=>assetChange('financial_terms',t.id,{description:e.target.value})}/></label>
 <label>金额（未知留空）<input value={t.amount??''} onChange={e=>assetChange('financial_terms',t.id,{amount:e.target.value||null})}/></label>
 <label>币种（未知留空）<input value={t.currency??''} onChange={e=>assetChange('financial_terms',t.id,{currency:e.target.value||null})}/></label>
 <label>计价单位<select value={t.unit} onChange={e=>assetChange('financial_terms',t.id,{unit:e.target.value})}>{Object.entries({unknown:'未确认',person_day:'每人每天',person_trip:'每人每趟',room:'每房',event:'每次事件'}).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
 <label>适用条件（每行一条）<textarea value={t.conditions.join('\n')} onChange={e=>assetChange('financial_terms',t.id,{conditions:e.target.value.split('\n').filter(Boolean)})}/></label>
 <label>起日<input type="date" value={t.valid_from||''} onChange={e=>assetChange('financial_terms',t.id,{valid_from:e.target.value||null})}/></label><label>止日<input type="date" value={t.valid_until||''} onChange={e=>assetChange('financial_terms',t.id,{valid_until:e.target.value||null})}/></label>
 <details><summary>原始依据</summary>{t.evidence.map((v:any,i:number)=><blockquote key={i}>{v.source_id} {v.pointer}<br/>{v.quote}</blockquote>)}</details>
 {['approved','conflict','retired'].map(decision=><button type="button" key={decision} disabled={dirty||!reviewNote.trim()} onClick={()=>void assetReview('financial_terms',t.id,decision)}>{decision==='approved'?'批准费用条件':decision==='conflict'?'标记冲突':'停用'}</button>)}
 </fieldset>)}</details>
 <button type="button" onClick={()=>void save()}>保存待审核修订</button><button type="button" disabled={dirty||!reviewNote.trim()||entity.facts.some((f:any)=>!['approved','retired'].includes(f.status))} onClick={()=>void review('approved')}>批准条目</button></fieldset>}
 {!catalogs.length&&<p>暂无目录。先新建配置草稿或导入候选资料。</p>}
 </section>
}
