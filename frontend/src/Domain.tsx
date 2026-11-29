import React from 'react';
export function RouteAnnotationScope({routes,ids,onChange}:{routes:any[],ids:string[],onChange:(ids:string[])=>void}){
 if(!routes.length)return null;
 return <fieldset><legend>这次标注适用的产品或模块</legend><p>产品事实请明确选择适用对象；通用沟通方法可不选，系统不会据此自动修改所有产品事实。</p>{routes.map(r=><label className="check" key={r.id}><input type="checkbox" checked={ids.includes(r.id)} onChange={e=>onChange(e.target.checked?[...ids,r.id]:ids.filter(id=>id!==r.id))}/>{r.names.zh||r.names.en||r.id}</label>)}</fieldset>
}
