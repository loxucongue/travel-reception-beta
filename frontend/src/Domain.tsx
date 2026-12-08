import React,{useState} from 'react';
const label=(r:any)=>r.names?.zh||r.names?.en||r.id;
export function RouteAnnotationScope({routes,ids,onChange}:{routes:any[],ids:string[],onChange:(ids:string[])=>void}){
 const [query,setQuery]=useState(''),[kind,setKind]=useState('');
 if(!routes.length)return null;
 const matches=routes.filter(r=>(!kind||r.kind===kind)&&[...Object.values(r.names||{}),r.id].join(' ').toLowerCase().includes(query.toLowerCase()));
 return <fieldset><legend>这次标注适用的产品或模块</legend><p>产品事实请选择适用对象；通用沟通方法可不选，不会据此自动修改所有产品。</p>
 <div className="cw-row"><input aria-label="搜索标注对象" placeholder="搜索线路、景点或模块名称" value={query} onChange={e=>setQuery(e.target.value)}/><select aria-label="标注对象类型" value={kind} onChange={e=>setKind(e.target.value)}><option value="">所有类型</option><option value="route">产品线路</option><option value="module">逐日模块</option><option value="knowledge">共享知识</option><option value="experience">景点体验</option><option value="destination">目的地</option></select></div>
 {ids.length>0&&<p>已选择：{ids.map(id=><button type="button" key={id} onClick={()=>onChange(ids.filter(v=>v!==id))}>{label(routes.find(r=>r.id===id))} ×</button>)}</p>}
 <div className="annotation-options">{matches.slice(0,20).map(r=><label className="annotation-option" key={r.id}><input type="checkbox" checked={ids.includes(r.id)} onChange={e=>onChange(e.target.checked?[...ids,r.id]:ids.filter(id=>id!==r.id))}/>{label(r)}</label>)}</div><small>共 {matches.length} 项，当前显示前20项；可搜索缩小范围。已选择 {ids.length} 项。</small></fieldset>
}
export function DestinationScope({routes,value,onChange}:{routes:any[];value:string;onChange:(v:string)=>void}){
 const selected=value.split(',').filter(Boolean);
 return <fieldset><legend>适用目的地</legend><p>可不选；沟通方法仍限定在当前服务模式，不代表自动批准所有产品事实。</p>{routes.filter(r=>r.kind==='destination').map(r=><label className="annotation-option" key={r.id}><input type="checkbox" checked={selected.includes(label(r))} onChange={e=>onChange((e.target.checked?[...selected,label(r)]:selected.filter(v=>v!==label(r))).join(','))}/>{label(r)}</label>)}</fieldset>
}
// Safe presentation only: React escapes every fragment; no HTML execution.
export function ReplyText({text}:{text:string}){
 return <>{text.split(/(\*\*[^*\n]+\*\*|`[^`\n]+`)/g).map((part,i)=>part.startsWith('**')&&part.endsWith('**')?<strong key={i}>{part.slice(2,-2)}</strong>:part.startsWith('`')&&part.endsWith('`')?<code key={i}>{part.slice(1,-1)}</code>:<React.Fragment key={i}>{part}</React.Fragment>)}</>
}
