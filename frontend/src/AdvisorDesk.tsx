import React,{useEffect,useState} from 'react';
import './advisorDesk.css';

const label:Record<string,string>={
 open:'待答', partial:'部分已答', answered:'已答，待反馈', resolved:'客户确认解决', withdrawn:'客户撤回', corrected:'已更正',
 pending:'待核实', needs_review:'需求有更新，需复核', checking:'核实中', done:'演练完成', claimed:'已认领', cancelled:'已撤销', current_platform:'只在这里聊',
 alternate_channel:'偏好其他渠道', allowed:'同意', declined:'拒绝', undecided:'未定', provided:'收到待核', unusable:'不可用',
 customer_reports_added:'客户自报已加', not_provided:'未提供', contact:'联系资料', other:'其他图片', unreadable:'无法辨认',
 valid:'可用', invalid:'不可用', added:'已核实添加', here:'当前会话', external:'其他渠道', unknown:'未知',
 channel_preference:'沟通偏好',external_consent:'站外联系许可',proactive_permission:'主动跟进许可',contact_status:'资料状态',
 decision_participants:'参与决定', party_size:'人数', selected_route:'已选线路', origin:'出发地', destination:'目的地',
 travel_party:'同行人', duration:'天数', dates:'日期', interests:'兴趣', concerns:'顾虑',current_priority:'当前重点',
 known:'明确',inferred:'推测',contact_invitation:'联系邀请',introduction:'图文介绍',quote:'报价',reply:'资料答复',
 message:'文字',consultation:'答疑',handoff:'交接回复',recommendation:'推荐',comparison:'比较',itinerary:'行程'
};
const title=(v:string)=>label[v]||v;
const path='/__reception_beta/api';

// The guest may choose a channel before an ordinary reply. Neither type of message proves a promise.
export function invitationReview(d:any,events:any[],sid:string,role:string,revision:number){
 if(!sid||!['admin','reviewer'].includes(role)||!d?.rehearsal_only||!d.release_id||d.revision!==revision)return;
 const claim=d.communication?.contact_status;
 if(claim?.value!=='provided'||claim.source_ids?.length!==1||!claim.source_ids[0])return;
 const contacts=d.tasks.filter((t:any)=>t.purpose==='review_contact'&&t.source_id===claim.source_ids[0]);
 const task=contacts[0];
 if(contacts.length!==1||!task.id||task.review_source||!['pending','claimed','checking'].includes(task.status)
   ||!task.rehearsal_only||task.release_id!==d.release_id)return;
 // /events is chronological. Never jump over a guest reply or a different advisor message.
 const messages=events.filter(e=>e.owner===sid&&e.kind==='message');
 const i=messages.findIndex(m=>m.id===task.source_id);
 const guest=messages[i],invite=messages[i-1];
 if(!invite?.id||guest?.data?.role!=='user'||guest.data.guest_image||invite.data?.role!=='assistant'
   ||!['contact_invitation','consultation'].includes(invite.data.action)||invite.data.release_id!==d.release_id
   ||typeof invite.data.content!=='string'||!invite.data.content.trim()
   ||!(Date.parse(invite.created_at)<Date.parse(guest.created_at))
   ||messages.filter(m=>m.id===guest.id||m.id===invite.id).length!==2)return;
 // An ordinary consultation has a message activity, never an invitation receipt.
 const receipts=d.activity.filter((a:any)=>a.kind===invite.data.action&&
  (a.kind==='consultation'?a.id===invite.id:a.message_id===invite.id));
 if(invite.data.action==='consultation'&&(invite.data.completion_scope!=='ordinary'||
    d.activity.some((a:any)=>a.kind==='contact_invitation'&&a.message_id===invite.id)))return;
 if(receipts.length!==1||receipts[0].release_id!==d.release_id)return;
 const recorded=d.tasks.filter((t:any)=>!t.purpose&&t.source_id===invite.id&&t.rehearsal_only
   &&t.release_id===d.release_id&&t.excerpt&&invite.data.content.includes(t.excerpt))
   .map(({status,excerpt}:{status:string;excerpt:string})=>({status,excerpt}));
 return {taskId:task.id,messageId:invite.id,content:invite.data.content as string,recorded};
}

type Review=NonNullable<ReturnType<typeof invitationReview>>;
function InvitationExcerpt({review,occupied,pick}:{review:Review;occupied:boolean;pick:(text:string)=>void}){
 const [selection,select]=useState('');
 const original=React.useRef<HTMLTextAreaElement>(null);
 const excerpt=(t:HTMLTextAreaElement)=>t.value.slice(t.selectionStart,t.selectionEnd).trim();
 const recorded=(text:string)=>review.recorded.some((r:{excerpt:string})=>r.excerpt===text);
 const duplicate=recorded(selection);
 return <details className="deskInvitation">
  <summary>核对留资前的顾问回复 · {review.recorded.length?'已有事项':'待判断'}</summary>
  <textarea ref={original} readOnly rows={5} aria-label="留资前一条顾问回复原文" value={review.content}
   onSelect={e=>select(excerpt(e.currentTarget))}/>
  {review.recorded.map(({excerpt,status}:{excerpt:string;status:string})=><p key={excerpt}>{title(status)} · {excerpt}</p>)}
  <small>{occupied?'请先处理已有草稿。':duplicate?'这段原句已记录。':[...selection].length>240?'请选取 240 字以内的原句。':
   '请判断是否答应交付资料。如有遗漏，选中顾问原句后补记，勿包含联系方式。'}</small>
  <button type="button" disabled={occupied||!selection||[...selection].length>240||duplicate}
   onClick={()=>{
    const text=original.current&&excerpt(original.current);
    if(text&&[...text].length<=240&&!recorded(text)&&review.content.includes(text))pick(text);
   }}>把选中原句带入补记框</button>
 </details>
}

export function AdvisorDesk({sid,role,events,api,changed,error,revision,routes}:{
 sid:string;role:string;routes:any[];events:any[];api:(path:string,method?:string,body?:unknown)=>Promise<any>;
 changed:(value:any)=>Promise<void>;error:(msg:string)=>void;revision:number
}){
 const [d,set]=useState<any>(),[busy,lock]=useState(false),[source,choose]=useState(''),[note,write]=useState(''),
       [channel,via]=useState('here'),[proof,explain]=useState(''),[preview,view]=useState(''),[tab,show]=useState('进展');
 const [grade,setGrade]=useState(''),[route,setRoute]=useState(''),[lang,setLang]=useState('zh'),[answer,setAnswer]=useState(''),[pace,setPace]=useState(''),[issue,setIssue]=useState('none'),[next,setNext]=useState('');
 const entry=React.useRef<HTMLDetailsElement>(null),field=React.useRef<HTMLTextAreaElement>(null);
 const languages:Record<string,string>=d?.languages||{zh:'中文',en:'英文'};
 const selectedLanguage=Object.hasOwn(languages,lang)?lang:Object.keys(languages)[0];
 const [picked,setPicked]=useState('');
 const url='/sessions/'+sid+'/desk',can=['admin','reviewer'].includes(role);
 const messages=events.filter(e=>e.owner===sid&&e.kind==='message');
 const original=(id:string)=>messages.find(m=>m.id===id)?.data;
 useEffect(()=>{let live=true;api(url).then(x=>{if(live)set(x)}).catch(e=>{if(live)error(String(e))});return()=>{live=false}},[sid,events,revision]);
 async function run(fn:()=>Promise<void>){
  lock(true);error('');
  try{await fn()}catch(e){error(String(e))}finally{lock(false)}
 }
 const action=(action:string,target:string,version=0,result='')=>void run(async()=>{
  set(await api(url,'POST',{action,target,version,result,request_id:crypto.randomUUID(),revision:d.revision,
   channel,evidence:action==='record'?note:proof}));
  write('');explain('');view('');setPicked('');
 });
 function upload(file:File){
  void run(async()=>{
   if(file.size>4194304)throw Error('图片上限 4 MB');
   const response=await fetch(path+url+'/images?request_id='+crypto.randomUUID(),{method:'POST',body:file,credentials:'same-origin'});
   const result=await response.json();
   if(!response.ok)throw Error(result.detail);
   await changed(result);
  });
 }
 if(!d)return <section className="desk">读取咨询进展…</section>;
 const review=invitationReview(d,events,sid,role,revision);
 const stale=!!picked&&(review?.taskId!==picked||review?.messageId!==source);
 const pending=d.tasks.filter((t:any)=>!['done','cancelled'].includes(t.status));
 const open=d.questions.filter((q:any)=>['open','partial'].includes(q.status));
 const latest=d.activity.find((a:any)=>a.kind==='contact_invitation');
 return <section className="desk">
  <header><strong>咨询进展</strong><small>{d.human?'人工接管':'自动接待'} · 演练</small></header>
  <div className="deskTabs">{['进展','交接预览','核实与待办'].map(t=><button key={t} aria-pressed={t===tab} onClick={()=>show(t)}>{t}</button>)}</div>
  <div className="deskScroll">
   <section className="deskSummary"><b>{pending.length} 项待办 · {open.length} 个待答</b>
    <p>{pending.length?'先核对已约定的交付内容。':open.length?'先回应尚未解释清楚的问题。':'结合最新原话判断是否还需补充。'}</p>
    <small>{latest?'已提出联系邀请':'暂无邀请回执'} · {d.verified.status?'资料核实 · '+title(d.verified.status):'暂无人工核实'}</small>
   </section>
   {tab!=='核实与待办'&&<>
    <h4>客户原话与问题</h4>
    {!d.questions.length&&<p>尚无已记录的问题。</p>}
    {d.questions.map((q:any)=><div className="deskRow" key={q.topic}><b>{title(q.status)}</b> {routes.find(r=>r.id===q.product_id)?.names?.zh||q.product_id}
     <p>「{q.quote}」</p>{q.feedback&&<p>最新反馈 · {q.feedback}</p>}
     {q.answer_id&&<details><summary>已答依据</summary>{original(q.answer_id)?.content||title(q.answer_type)}</details>}
     {q.status==='partial'&&q.remaining&&<p>待核 · {q.remaining}</p>}</div>)}
    <h4>旅行计划</h4>
    {Object.entries(d.notes).flatMap(([key,item]:any)=> (item.state?[item]:Object.values(item)).map((v:any,i:number)=>
     <p key={key+i}>{title(key)} · {title(v.state)}　{v.evidence.at(-1)?.quote}</p>))}
    <h4>联系方式与许可</h4>
    {['channel_preference','external_consent','contact_status','proactive_permission'].map(k=><p key={k}>{title(k)}　{title(d.communication[k]?.value||'unknown')}</p>)}
    <h4>已约定事项</h4>
    {d.tasks.map((t:any)=><p key={t.id}>{title(t.status)} · {title(t.channel)} · {t.excerpt} · {t.owner_id?'已分配':'待认领'}</p>)}
    <details open={tab==='交接预览'}><summary>已展示记录（{d.activity.length}）</summary>
     {d.activity.map((a:any)=><p key={a.id}>{title(a.kind)} {a.product_id} {a.complete===false?'部分展示':''} · {a.id.slice(0,7)}</p>)}
    </details>
    <details><summary>问题变更历史</summary>{d.changes.map((x:any,i:number)=><p key={i}>{title(x.after.status)} · {x.after.feedback||x.after.quote}</p>)}</details>
    {tab==='交接预览'&&<small>配置 {d.release_id.slice(0,8)} · {d.handoff_card?'交接单 '+d.handoff_card.slice(0,8):'预览未派单'} · 无外部发送</small>}
   </>}
   {tab==='进展'&&<details>
    <summary>整段复核{d.review?.revision===d.revision&&d.review.last_message_id===messages.at(-1)?.id?' · 已记录':''}</summary>
    <fieldset disabled={busy}>
     <label>评估线路<select value={route} onChange={e=>setRoute(e.target.value)}><option value="">请选择</option>
       {routes.map(r=><option key={r.id} value={r.id}>{r.names.zh||r.names.en||r.id}</option>)}</select></label>
     <label>主要表达<select value={selectedLanguage||''} onChange={e=>setLang(e.target.value)}>{Object.entries(languages).map(([k,name])=><option key={k} value={k}>{name}</option>)}</select></label>
     <label>问题答清楚了吗<select value={answer} onChange={e=>setAnswer(e.target.value)}><option value="">请选择</option><option value="yes">清楚</option><option value="partly">部分</option><option value="no">没有</option></select></label>
     <label>接待节奏<select value={pace} onChange={e=>setPace(e.target.value)}><option value="">请选择</option><option value="helpful">有帮助</option><option value="neutral">一般</option><option value="pressure">有催促感</option></select></label>
     <label>下一步你会怎么做<textarea value={next} maxLength={350} onChange={e=>setNext(e.target.value)} placeholder="可选，请勿填联系方式"/></label>
     <label>整段评价<select value={grade} onChange={e=>setGrade(e.target.value)}><option value="">请选择</option><option value="usable">可用</option><option value="polish">可用，可润色</option><option value="major">明显影响接待</option><option value="critical">不可接受</option></select></label>
     <label>主要问题<select value={issue} onChange={e=>setIssue(e.target.value)}><option value="none">无或待判断</option><option value="facts">资料</option><option value="retrieval">检索与展示</option><option value="memory">顾虑记忆</option><option value="method">沟通方法</option><option value="execution">执行</option></select></label>
     <button disabled={!grade||!answer||!pace||!route||!messages.length||!selectedLanguage} onClick={()=>void run(async()=>{
       await api(url+'/review','POST',{revision:d.revision,last_message_id:messages.at(-1)?.id,route_id:route,language:selectedLanguage,quality:grade,answered:answer,pace,next_step:next,issue});
       set(await api(url));setGrade('')
     })}>保存复核</button>
     <p>保存整段判断。针对某句改进请用消息旁的标注入口。</p>
    </fieldset>
   </details>}
   {tab==='核实与待办'&&<fieldset disabled={busy}>
    <h4>客户图片</h4><small>仅上传脱敏样图，JPG 或 PNG，最大 4 MB。</small>
    <input type="file" aria-label="上传演练图片" accept="image/png,image/jpeg" onChange={e=>{const f=e.target.files?.[0];if(f)upload(f);e.target.value=''}}/>
    {d.images.map((f:any)=><div key={f.id} className="deskRow"><b>{title(f.review)}</b>
     {can&&<><button onClick={()=>view(preview===f.id?'':f.id)}>{preview===f.id?'收起图片':'受限预览'}</button>
      {preview===f.id&&<img src={path+url+'/images/'+f.id} alt="待人工核实的客户图片"/>}
      {['contact','other','unreadable'].map(r=><button key={r} onClick={()=>{choose(f.message_id);action('review_image',f.id,f.revision,r)}}>{title(r)}</button>)}</>}</div>)}
    {can&&<>
     <h4>人工核实</h4>
     <label>来源消息<select value={source} onChange={e=>{choose(e.target.value);if(picked){write('');setPicked('')}}}><option value="">选择一条原话</option>
      {messages.map((m,i)=><option value={m.id} key={m.id}>{i+1} · {m.data.role==='user'?'客户':'顾问'} · {m.data.guest_image?'图片':new Date(m.created_at).toLocaleTimeString()}</option>)}</select></label>
     <label>核实依据<input placeholder="勿填联系方式" value={proof} onChange={e=>explain(e.target.value)}/></label>
     {['valid','invalid','added','pending'].map(r=><button key={r} disabled={original(source)?.role!=='user'||!proof.trim()} onClick={()=>action('verify_contact',source,d.verified.version||0,r)}>{title(r)}</button>)}
     <h4>交付待办</h4>
     {d.tasks.map((t:any)=><div className="deskRow" key={t.id}><p>{title(t.status)} · {title(t.channel)} · {t.excerpt}</p>
      {review&&review.taskId===t.id&&<InvitationExcerpt key={review.messageId} review={review}
       occupied={!!(note.trim()||proof.trim())} pick={text=>{
        choose(review.messageId);write(text);via('undecided');setPicked(t.id);
        if(entry.current)entry.current.open=true;
        field.current?.focus();
       }}/>}
      {pending.includes(t)&&['claim','checking','done','cancelled'].map(a=><button key={a} disabled={['done','cancelled'].includes(a)&&!proof.trim()} onClick={()=>action(a,t.id,t.revision)}>{a==='claim'?'认领':title(a)}</button>)}</div>)}
     <small>完成和撤销需要填写上方核实依据。演练结果不会发送到外部。</small>
     <details ref={entry}><summary>补记客户请求或已承诺事项</summary>
      {picked&&<small>{stale?'关联已变化，请清空原句后重新核对。':'已选留资前的顾问原句。确认交付内容和渠道后再补记。'}</small>}
      <textarea ref={field} value={note} onChange={e=>{write(e.target.value);if(!e.target.value.trim())setPicked('')}} placeholder="从上方选中的消息中摘录原句"/>
      <select value={channel} onChange={e=>via(e.target.value)}>{['here','external','undecided'].map(c=><option key={c} value={c}>{title(c)}</option>)}</select>
      <button disabled={stale||!source||!note.trim()||!!picked&&([...note].length>240||!review?.content.includes(note.trim()))} onClick={()=>action('record',source)}>补记待办</button></details>
    </>}
   </fieldset>}
  </div>
 </section>
}
