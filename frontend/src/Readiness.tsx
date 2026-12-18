import React,{useEffect,useState} from 'react';
import {IntroductionPreview} from './IntroductionPreview';
import {QuoteView} from './QuoteView';
import './readiness.css';

const gapNames:Record<string,string>={
 child_price:'缺少适用的儿童计价条件，不能直接按成人计算',conditional_price_confirmation:'价格条件尚未转成可计算规则',
 price_validity:'缺少完整有效期',party_conditions:'缺少适用人数范围',amount_or_unit:'金额或计价单位待核对',
 approved_price_calculation:'计价方法待审核',approved_price_eligibility:'适用条件待审核',approved_price_prerequisites:'报价前的确认条件待审核',
 reference_terms_review:'参考价格的条件待审核',reference_condition_conversion:'参考条件尚待整理',
 applicable_retail_price:'找不到符合本次条件的对客价格，仍可另行核价',departure_weekday:'出发星期不符合部分价格条件',
 minimum_notice_days:'部分价格要求更早确认',excluded_date:'查询日期在部分价格的排除范围内'
};

function FeeCheck({row:r}:{row:any}){
 if(!r.presentation_enabled||!r.read_enabled)return <p>本模式未同时开放读取和展示，不能直接引用费用原文。</p>;
 return <section className="sample-card" aria-label="费用原文核对">
  <h4>可直接回复的费用原文</h4>
  {['included','excluded'].map(key=><p key={key}>{r.fee_preview[key]||
   ((key==='included'?'包含':'不含')+' · '+(!r.fees[key]?'没有可读取的对应条目':r.fees[key]>1?'存在多条记录，需核实适用范围':'本版本、模式及语言下未取得可直接引用的文字'))}</p>)}
  <small>原文直引与报价卡的授权分开核对。没有可直引文字时，不能据此认定产品不包含该项目。</small>
 </section>
}

function FareCheck({row:r,language}:{row:any,language:string}){
 if(!r.quote_enabled||!r.quote_status)return null;
 return <>
  {!!r.quote_gaps.length&&<section aria-label="试算条件待核实"><h4>试算中需要核实的条件</h4><ul>{r.quote_gaps.map((k:string)=><li key={k}>{gapNames[k]||'该项条件待审核'}</li>)}</ul></section>}
  {r.quote_preview?<section className="sample-card"><h4>报价卡预览 · 仅按本次条件试算</h4>
    <QuoteView result={r.quote_preview} language={language}/>
   </section>:<p>{r.presentation_enabled?'本次条件缺少所选语言的完整报价文案，不能交付报价卡。':'当前范围允许查价，未开放展示，客户不会收到这张报价卡。'}</p>}
 </>
}

type Version={id:string;kind:string;name:string;modes:Record<string,string>;languages?:Record<string,string>;markets?:Record<string,Record<string,string>>};
const baseLanguages={zh:'中文',en:'英文'};
type Request=(path:string,method?:string,body?:unknown)=>Promise<any>;
const columns=['启发兴趣','图文介绍','费用解释','报价','顾虑解答','沉默跟进','联系承接'];
const pages=['关联素材','图文介绍','事实与行程','价格与条款','事实与行程','关联素材','概览'];
const availability:Record<string,string>={disabled:'展示关闭',scope:'模式不符',locale_scope:'语言范围不符',translation_missing:'缺译文或配图',no_package:'缺介绍包',conflict:'多个适用包',unavailable_item:'引用不可用',missing_blob:'文件异常',available:'可取出'};
const label=(x:boolean)=>x?'开启':'关闭';
function StayCheck({stay}:{stay?:{state:string; nights?:{night:number;location:string|null}[]}}){
 if(!stay)return null;
 const nights=stay.nights||[];
 const missing=nights.filter(n=>!n.location).map(n=>n.night);
 return <section className="sample-card" aria-label="逐晚住宿核对">
  <h4>逐晚住宿核对</h4>
  {stay.state==='day_trip'?<p>行程标注为一天，未按跨日行程统计。</p>:!nights.length?
   <p>暂无可逐晚核对的行程。请核对天数、每日安排与住宿字段。游览地点不能作为当晚住宿依据。</p>:<>
    <p>共 {nights.length} 晚，{nights.length-missing.length} 晚有参考地点{missing.length?'。第 '+missing.join('、')+' 晚待核实。':'。'}</p>
    <ol className="stay-nights">{nights.map(n=><li key={n.night} className={n.location?'':'stay-gap'}>
      <span>第 {n.night} 晚</span><strong>{n.location||'待核实'}</strong></li>)}</ol>
    <p>同一地点可以有不同酒店。实际入住、连住和换房次数仍需另行确认。</p>
  </>}
 </section>
}

function stayGap(row:any){return ['partial','unverified'].includes(row.stays?.state)}
function cells(r:any){
 if(r.unavailable)return columns.map(()=>['待审核','产品尚未进入可用目录，请核对资料审核状态。']);
 const sample=r.quote_status==='needs_customer_confirmation'?'待客户确认':r.quote_status==='not_applicable'?'条件不符':r.quote_status?(r.offer_count?'有报价':r.reference_count?'仅参考':'需核对'):r.fares.retail?'有零售价':r.fares.reference?'有参考价':'待核价';
 return [
 [!r.search_enabled?'搜索关闭':!r.read_enabled?'读取关闭':r.themes.length?r.themes.length+' 个主题':r.summary?'有简介':r.materials?'有关联素材':'待补主题','可供检索的主题 · '+(r.themes.join('、')||'待补或未开放')+'。素材关联 '+r.materials+' 项，需核实是否适合首次介绍。'],
 [availability[r.intro],r.intro==='available'?'取出 '+r.items.length+' 项，含 '+r.shown_images+' 张图片。下方为原资料预览，请核对图文语言和适用市场。':'检查模式范围、引用、素材完整性和展示权限。'],
 [!r.presentation_enabled?'展示关闭':!r.read_enabled?'读取关闭':r.coverage.length===2?'可直接展示':r.coverage.length?'部分可展示':'需核对授权','可读包含 '+r.fees.included+' 项，不含 '+r.fees.excluded+' 项。当前语言可直接展示 · '+(r.coverage.map((k:string)=>k==='included'?'包含':'不含').join('、')||'无')+'。'],
 [!r.quote_enabled?'报价关闭':!r.presentation_enabled?'仅可查询':r.quote_status&&!r.quote_preview?'报价缺译文':sample,'零售价记录 '+(r.fares.retail||0)+' 条，参考价记录 '+(r.fares.reference||0)+' 条。'+(r.quote_status?'指定条件返回 '+r.offer_count+' 个报价、'+r.reference_count+' 个参考结果。请再核实适用市场和服务条件。':'选择出发日后可按人数和团型试算。') ],
 [!r.read_enabled?'读取关闭':r.stays?.state==='unverified'?'未列逐晚住宿':r.stays?.missing?'待核 '+r.stays.missing+' 晚':r.stays?.state==='documented'?'可查 '+r.stays.nights.length+' 晚':r.public_facts+' 项事实',r.read_enabled?'可读事实 '+r.public_facts+' 项，含共享资料。此处核对逐晚住宿依据，仍需结合咨询验证其他顾虑。':'此模式未开放资料读取。'],
 [r.scheduled||r.silence?'可评估':'未启用','主动安排工具'+label(r.scheduled)+'，回复后自动评估'+label(r.silence)+'。介绍包外关联素材 '+r.other_materials+' 项，实际使用前仍需检查触达权限与已展示记录。'],
 [r.invites?'可提议':'原地服务','邀联工具'+label(r.invites)+'，交接工具'+label(r.handoff)+'。仍须遵循该模式接待方法与客户意愿，不能据此认定已取得联系方式。']
 ];
}

export function ModePicker({drafts,value,onChange}:{drafts:any[];value:string[];onChange:(v:string[])=>void}){
 const options=new Map<string,string>(value.map(k=>[k,k]));
 drafts.forEach(d=>Object.entries(d.data.modes||{}).forEach(([k,v]:[string,any])=>options.set(k,v.name)));
 return <fieldset><legend>适用接待模式</legend>
 <p>{value.length?'仅对勾选模式开放':'未限制模式，包含将来新增的模式'}</p>
 {[...options].map(([k,n])=><label key={k}><input type="checkbox" checked={value.includes(k)}
 onChange={e=>{if(!e.target.checked&&value.length===1&&!confirm('取消最后一个勾选将对所有模式开放，确认继续？'))return;
 onChange(e.target.checked?[...value,k]:value.filter(x=>x!==k))}}/>{n}</label>)}
 </fieldset>
}

export function Readiness({catalog,open,request}:{catalog:any;open:(id:string,tab:string)=>void;request:Request}){
 const path='/console/catalogs/'+encodeURIComponent(catalog.id);
 const [versions,setVersions]=useState<Version[]>([]),[version,setVersion]=useState(''),[mode,setMode]=useState('');
 const [language,setLang]=useState('zh'),[asOf,setAsOf]=useState(new Intl.DateTimeFormat('sv-SE',{timeZone:'Asia/Shanghai'}).format(new Date()));
 const [market,setMarket]=useState('');
 const [departure,setDay]=useState(''),[party,setParty]=useState('2'),[children,setChildren]=useState('0'),[group,setGroup]=useState('shared');
 const [q,setQ]=useState(''),[filter,setFilter]=useState(''),[error,setError]=useState(''),[result,setResult]=useState<any>(),[selected,select]=useState<[string,number]>(['',1]);
 const [refresh,recheck]=useState(0);
 const [area,setArea]=useState(''),[inspectMedia,inspect]=useState(false);
 const mediaSrc=(id:string)=>'/__reception_beta/api/'+(active?.kind==='draft'?'domain/catalog/'+encodeURIComponent(catalog.id):'releases/'+encodeURIComponent(version))+'/materials/'+encodeURIComponent(id)+(active?.kind==='draft'?'/preview':'/content');
 const active=versions.find(v=>v.id===version);
 const markets=active?.markets?.[mode]||{};
 function chooseVersion(v:Version){
  if(v.id===version)return;
  setResult(null);setVersion(v.id);setArea('');setMarket('');
  const languages=Object.keys(v.languages||baseLanguages);
  setLang(current=>languages.includes(current)?current:languages[0]);
  setMode(current=>current in v.modes?current:Object.keys(v.modes)[0]||'');
 }
 useEffect(()=>{let live=true;request(path+'/versions').then((vs:Version[])=>{
  if(!live)return;setVersions(vs);if(vs.length)chooseVersion(vs.find(v=>v.kind==='draft')||vs[0]);else setError('当前目录没有关联配置，请先创建草稿。')
 }).catch(e=>{if(live)setError(String(e))});return()=>{live=false}},[path,request]);
 useEffect(()=>{
  if(!version||!mode)return;
  let live=true;setError('');setResult(null);
  if(!asOf||!party||!children||Number(children)>Number(party)||Number(party)<1||Number(children)<0||Number(party)>100||departure&&departure<asOf){setError('请核对人数、儿童数及出发日期。');return}
  const timer=setTimeout(()=>request(path+'/readiness/'+encodeURIComponent(version),'POST',{
    mode,language,...(market?{market}:{}),inspect_linked_media:inspectMedia,as_of:asOf,departure:departure||null,party:Number(party),children:Number(children),group
  }).then(data=>{if(live)setResult(data)}).catch(e=>{if(live)setError(String(e))}),240);
  return()=>{live=false;clearTimeout(timer)}
 },[path,version,mode,market,language,asOf,departure,party,children,group,refresh,request,inspectMedia]);
 const areas=new Map<string,string>();
 for(const r of result?.rows||[])for(const [id,name] of Object.entries(r.destinations||{}))areas.set(id,String(name));
 const rows=(result?.rows||[]).filter((r:any)=>(!area||Object.prototype.hasOwnProperty.call(r.destinations||{},area))&&
  [r.name,r.id,...Object.values(r.destinations||{})].join(' ').toLowerCase().includes(q.trim().toLowerCase())&&
  (!filter||filter==='stays'&&stayGap(r)||filter==='issues'&&r.intro!=='available'||filter==='fees'&&r.coverage?.length!==2||filter==='ready'&&r.intro==='available'||filter==='media'&&r.linked_media?.some((m:any)=>m.integrity==='failed')||filter==='review'&&r.reviews?.length));
 const focus=rows.find((x:any)=>x.id===selected[0])||rows[0],col=selected[1];
 const detail=focus&&cells(focus)[col];
 return <section className="readiness">
  <div className="cw-heading"><div><h2>产品接待能力</h2><span>按配置实查 · 不调用模型 · 不发送消息</span></div><button onClick={()=>recheck(n=>n+1)}>重新检查</button></div>
  <div className="cw-card controls">
   <label className="version">资料版本<select value={version} onChange={e=>chooseVersion(versions.find(v=>v.id===e.target.value)!)}>
    {versions.map(v=><option key={v.id} value={v.id}>{v.kind==='draft'?'草稿':'冻结版'} · {v.name} · {v.id.slice(-6)}</option>)}</select></label>
   <label>接待模式<select value={mode} onChange={e=>{setMode(e.target.value);setMarket('')}}>{Object.entries(active?.modes||{}).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
   {!!Object.keys(markets).length&&<label>入口市场<select value={market} onChange={e=>setMarket(e.target.value)}><option value="">未指定</option>{Object.entries(markets).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>}
   <label>展示语言<select value={language} onChange={e=>setLang(e.target.value)}>{Object.entries(active?.languages||baseLanguages).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></label>
   <label>检查文件<select value={inspectMedia?'all':'intro'} onChange={e=>{inspect(e.target.value==='all');setFilter('')}}><option value="intro">仅介绍包</option><option value="all">含线路直接关联素材</option></select></label>
   <label>业务日期<input type="date" value={asOf} onChange={e=>setAsOf(e.target.value)}/></label>
   <label>试算出发日<input type="date" min={asOf} value={departure} onChange={e=>setDay(e.target.value)}/></label>
   <label>总人数<input type="number" min="1" max="100" value={party} onChange={e=>setParty(e.target.value)}/></label>
   <label>其中儿童<input type="number" min="0" value={children} onChange={e=>setChildren(e.target.value)}/></label>
   <label>试算团型<select value={group} onChange={e=>setGroup(e.target.value)}><option value="shared">拼团</option><option value="private">独立团</option><option value="custom">定制</option></select></label>
  </div>
  {error?<p role="alert">{error}</p>:!result?<p role="status">正在核对产品引用和文件…</p>:<>
   <div className="cw-row"><input aria-label="查找产品" placeholder="查找产品" value={q} onChange={e=>setQ(e.target.value)}/><select aria-label="按目的地筛选" value={area} onChange={e=>setArea(e.target.value)}><option value="">全部目的地</option>{[...areas].map(([id,name])=><option key={id} value={id}>{name}</option>)}{area&&!areas.has(area)&&<option value={area}>当前范围无此目的地</option>}</select><select aria-label="筛选检查项"  value={filter} onChange={e=>{setFilter(e.target.value);if(e.target.value==="stays")select(["",4])}}><option value="">所有线路</option><option value="issues">介绍包需处理</option><option value="ready">介绍包可取出</option><option value="fees">费用展示需核对</option><option value="stays">住宿资料待核</option><option value="media">已查文件异常</option><option value="review">有人工复核</option></select>
    <span>{rows.length} / {result.rows.length} 条 · 已检查 {result.checked_blobs} 个文件 · {result.invalid_blobs} 个异常 · {result.digest.slice(0,10)}</span></div>
   <p>点击单元格检查依据。可取出仅代表工具返回，产品适用范围、资料语言和接待效果仍需复核。</p>
   <div className="matrix-wrap"><table><thead><tr><th>产品</th>{columns.map(c=><th key={c}>{c}</th>)}</tr></thead>
    <tbody>{rows.map((r:any)=><tr key={r.id}><th scope="row">{r.name}</th>{cells(r).map(([label],i)=><td key={i}><button aria-pressed={focus.id===r.id&&i===col} aria-label={r.name+' '+columns[i]+' '+label} className={i===1&&r.intro!=='available'||i===4&&stayGap(r)?'issue':''} onClick={()=>{select([r.id,i]);requestAnimationFrame(()=>document.querySelector('.matrix-detail')?.scrollIntoView({block:'nearest'}))}}>{label}</button></td>)}</tr>)}</tbody></table></div>
   {!focus?<p>没有匹配的产品。</p>:<section className="cw-card matrix-detail" aria-live="polite">
    <div className="cw-heading"><h3>{focus.name} · {columns[col]}</h3>{active?.kind==='draft'?<button onClick={()=>open(focus.id,pages[col])}>定位到{pages[col]}</button>:<span>冻结版只读</span>}</div>
    <p>{detail[1]}</p>
    {focus.locale_allowed===false&&<p>此语言未覆盖当前市场、接待模式与产品组合。查价、读取和展示权限分别核对。</p>}
    {!!focus.locale_gaps?.length&&<p>本次检查缺少的语言资源 · {focus.locale_gaps.join('、')}</p>}
    {col===4&&focus.read_enabled&&<StayCheck stay={focus.stays}/>}
    {!focus.unavailable&&col===2&&<FeeCheck row={focus}/>}
    {col===3&&result.probe.departure&&<p>出发 {result.probe.departure} · {result.probe.party} 人（含儿童 {result.probe.children} 人） · {({shared:'拼团',private:'独立团',custom:'定制'} as Record<string,string>)[result.probe.group]} · 按 {result.probe.as_of} 查询</p>}
    {!focus.unavailable&&col===3&&<FareCheck row={focus} language={result.probe.language}/>}
    <p>目的地 · {Object.values(focus.destinations||{}).join('、')||'未指定或不可读'}　资料市场 · {focus.source_markets?.join('、')||'未单独标明'}。客人身份和服务资格需另行确认。</p>
    {col===0&&focus.summary&&<p>产品简介 · {focus.summary}</p>}
    {[0,1,5].includes(col)&&!!focus.linked_media?.length&&<details className="linked" key={focus.id}>
     <summary>查看线路直接关联素材（{focus.linked_media.length}）</summary>
     <p>“介绍包外”只代表本次展示包没有包含。不同语言的同一张图或曾经展示的内容，不一定适合再次发送。</p>
     <div>{focus.linked_media.map((m:any)=><figure key={m.id}>
       {m.integrity!=='failed'&&<a href={mediaSrc(m.id)} target="_blank" rel="noreferrer">{m.image?<img src={mediaSrc(m.id)} loading="lazy" alt={m.caption||'线路关联图'}/>:'打开素材'}</a>}
       <figcaption><b>{m.in_package?'介绍包内':'介绍包外'} · {m.integrity==='unchecked'?'文件未检查':m.integrity==='valid'?'文件哈希通过':'文件异常'}</b>
       <p>{m.caption||'说明待补'}</p><small>地点 · {typeof m.location==='string'?m.location:'未核实'}　季节 · {typeof m.season==='string'?m.season:'未核实'}</small></figcaption>
     </figure>)}</div>
    </details>}
    <p>咨询效果 · {focus.reviews?.length?focus.reviews.length+' 段人工复核（按冻结版、模式、市场与语言汇总，非本次试算结果）':'此范围暂无对应复核'}</p>
    {focus.reviews?.map((r:any)=><a key={r.session_id} href={'#/演练?session='+encodeURIComponent(r.session_id)} target="_blank" rel="noreferrer">查看会话 {r.session_id.slice(0,6)} · {({usable:'可用',polish:'可润色',major:'明显影响接待',critical:'不可接受'} as Record<string,string>)[r.grade]}　</a>)}
    {mode==='en_advisor'&&col===6&&<p>先在原平台提供帮助。客户希望取得完整资料且愿意继续时，再询问合适的接收方式。</p>}
    {col===1&&focus.package_modes?.map((scope:string[],i:number)=><p key={i}>适用模式 · {scope.map(k=>active?.modes[k]||k).join('、')||'全部模式'}</p>)}
    {col===1&&focus.intro==='available'&&<IntroductionPreview items={focus.items} image={item=>{
      const src=mediaSrc(item.material_id);
      return <a href={src} target="_blank" rel="noreferrer" title="查看原图"><img loading="lazy" alt="线路图片 · 查看原图" src={src}/></a>
    }}/>}
   </section>}
  </>}
 </section>
}
