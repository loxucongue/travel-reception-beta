"""Read-only rehearsal inventory. Keep detailed route receipts on the private workstation."""
from collections import Counter
from html import escape
from pathlib import Path

from beta.catalog_release import release_tool_contracts
from beta.config import digest
from beta.db import Base, factory
from beta.readiness import Probe, inspect_catalog
from scripts.advisor_comparison_20261215 import SOCIAL, ROOT, read, write
from scripts.advisor_preview_20261215 import exercise


def check(folder=SOCIAL):
    snap=read(folder/'trial/candidate.json')
    release_tool_contracts(snap)
    if not snap['trial_only'] or snap['digest']!=digest({k:v for k,v in snap.items() if k!='digest'}):
        raise ValueError('Unexpected release')
    engine,sessions=factory('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    inventory={}
    counts=Counter()
    for mode in snap['config']['modes']:
        for lang in ('zh','en'):
            probe=Probe(mode=mode,language=lang,as_of='2026-12-15')
            rows=inspect_catalog(snap,probe,Path('data/blobs'))['rows']
            for row in rows:
                if row['intro'] not in ('available','scope') or row.get('missing'):
                    raise ValueError((row['id'],row.get('intro')))
                exercise(sessions,snap,row,probe)
                counts[row['intro']]+=1
                key=row['id']
                item=inventory.setdefault(key,dict(name=row['name'],modes=[],bands=[]))
                if row['intro']=='available':
                    item['modes'].append(dict(mode=mode,language=lang,images=row['shown_images'],
                        paragraphs=sum(i['kind']!='material' for i in row['items'])))
    for p in snap['catalog']['prices']:
        if p['audience']!='customer' or p['status']!='approved' or p['kind'] not in ('retail','reference'):
            continue
        route=next(r for r in snap['catalog']['entities'] if r['id']==p['product_id'])
        if p['id'] not in route['offer_ids']:
            raise ValueError('Unlinked public fare')
        inventory[route['id']]['bands'].append({k:p.get(k) for k in
            ('kind','group_type','party_min','party_max','valid_from','valid_until')})
    write(folder/'desk-coverage.json',dict(counts=counts,inventory=inventory,digest=snap['digest']))
    report(inventory)
    print(counts,len(inventory),sum(bool(p['bands']) for p in inventory.values()))


def report(inventory):
    cards=[]
    names={'sales':'中文销售','au_chinese':'澳洲中文','platform':'原平台咨询','en_advisor':'英文咨询'}
    for p in sorted(inventory.values(),key=lambda p:-len(p['bands'])):
        bands=p['bands']
        available=set(b['kind'] for b in bands)
        grade='retail' if 'retail' in available else 'reference' if available else 'manual'
        label={'retail':'可按条件核价','reference':'仅参考价','manual':'需另行核价'}[grade]
        scope=[]
        for (kind,group,start,end),qty in Counter((b['kind'],b['group_type'],b['valid_from'],b['valid_until']) for b in bands).items():
            group={'private':'包团','shared':'拼团'}.get(group,'其他')
            dates=f'{start} 至 {end}' if start and end else '日期适用性待确认'
            scope.append(f'{group} · {qty} 档 · {dates}')
        if not scope:
            scope=['当前没有关联对客价目。先解答已有资料覆盖的问题，有报价需求时登记核价。']
        details=''.join(f'<li>{names[m["mode"]]} · {"中文" if m["language"]=="zh" else "英文"}展示 · {m["images"]} 图 {m["paragraphs"]} 段</li>' for m in p['modes'])
        cards.append(f'<article class="{grade}"><span>{label}</span><h2>{escape(p["name"])}</h2><p>{"<br>".join(scope)}</p><details><summary>查看可展示的 {len(p["modes"])} 种组合</summary><ul>{details}</ul></details></article>')
    page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
    <title>线路介绍与核价能力</title><style>
    *{box-sizing:border-box}body{background:#f2f6f5;color:#173934;font:15px/1.65 system-ui;margin:0 auto;max-width:1140px;padding:22px}
    header{padding:15px 4px 22px}a,summary{color:#006554;cursor:pointer}h1{font-size:26px;margin:10px 0}
    section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(305px,100%),1fr));gap:14px}
    article{background:white;border:1px solid #dde8e6;border-radius:15px;padding:18px}h2{font-size:18px;margin:10px 0}
    span{display:inline-block;padding:2px 9px;border-radius:7px;background:#ffefd9;color:#93510b;font-size:13px}
    .reference span{background:#e3edff;color:#235187}.retail span{background:#d0f5e9;color:#065344}p{color:#47615e}
    ul{padding-left:17px;font-size:13px}button{border:1px solid #add5cb;background:#fff;border-radius:16px;padding:7px 12px;cursor:pointer;margin:3px}
    button[aria-pressed=true]{background:#066556;color:white}nav{margin-bottom:14px}</style>
    <header><a href="顾问接待对照.html">查看有序图文介绍 ↗</a><h1>线路介绍与核价能力</h1>
    12 月 15 日 · 独立演练 · 组合指接待模式与展示语言。图文按真实展示工具逐项核对，价目仅表示存在关联记录。
    <br>实际团费还要看团期、人数、团型及服务条件。没有关联价目的线路仍可介绍和答疑。</header>
    <nav></nav><section>CARDS</section><script>
    const rows=[...document.querySelectorAll('article')];
    for(const [k,t] of Object.entries({all:'全部',retail:'按条件核价',reference:'仅参考价',manual:'另行核价'})){
      const b=document.createElement('button'),show=r=>k==='all'||r.classList.contains(k);
      b.textContent=t+' '+rows.filter(show).length;b.setAttribute('aria-pressed',k==='all');
      b.onclick=()=>{for(const r of rows)r.hidden=!show(r);for(const s of document.querySelectorAll('button'))s.setAttribute('aria-pressed',s===b)};
      document.querySelector('nav').append(b)}
    </script></html>"""
    (ROOT/'线路接待核对-1215.html').write_text(page.replace('CARDS',''.join(cards)),encoding='utf8')


if __name__=='__main__':
    check()
