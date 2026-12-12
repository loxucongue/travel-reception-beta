"""Offline per-route image review for a local, previously audited trial."""
from html import escape
from pathlib import Path
import os

from scripts.advisor_continuity_trial import WORK, read
from beta.catalog_release import compile_catalog_release
from beta.readiness import valid_blob


def build(folder,root):
    report=read(folder/'report.json')
    graph=read(folder/'catalog.json')
    cfg=read(folder/'configuration.json')
    if report['digest']!=compile_catalog_release(cfg,graph,trial=True)['digest'] or report['stats']['issues']:
        raise ValueError('Re-run audit for this candidate')
    root=root.resolve()
    entities={e['id']:e for e in graph['entities']}
    materials={m['id']:m for m in graph['materials']}
    modes=report['modes']
    checked=set()

    def figure(key):
        m=materials[key]
        sha=m['sha256']
        if (m['status']!='approved' or m['usage_permission']['state']!='known'
                or m['usage_permission']['value'] is not True or not m['mime_type'].startswith('image/')):
            raise ValueError('Unapproved media')
        if key not in checked and not valid_blob(root,sha):
            raise ValueError('Changed image')
        checked.add(key)
        src=escape(Path(os.path.relpath(root/sha,folder)).as_posix())
        return (f'<figure><a href="{src}" target="_blank" rel="noopener"><img src="{src}" loading="lazy" alt="查看原图"></a>'
                f'<figcaption>{escape(m["caption"] or key)}</figcaption></figure>')

    rows=[]
    for rid in next(iter(modes.values()))['routes']:
        item=entities[rid]
        title=escape(item['names'].get('zh') or next(iter(item['names'].values())))
        groups={}
        for mode,v in modes.items():
            route=v['routes'][rid]
            direct=tuple(sorted(set(route['package']+route['other'])))
            groups.setdefault(direct,[]).append(escape(cfg['modes'][mode]['name']))
        gallery=''
        for keys,scopes in groups.items():
            if keys:
                gallery+=('<details><summary>查看 '+str(len(keys))+' 张关联图片</summary><p>'+'、'.join(scopes)
                          +'</p><div>'+''.join(figure(k) for k in keys)+'</div></details>')
            else:
                gallery+='<strong>无直接关联图片</strong>'
        cells=''
        for value in modes.values():
            count=len(value['routes'][rid]['package'])
            cells+=f'<td>{count or "—"}</td>'
        rows.append((bool(any(groups)),title,'<tr><th scope="row">'+title+gallery+'</th>'+cells+'</tr>'))
    headers=''.join('<th>'+escape(cfg['modes'][mode]['name'])+'</th>' for mode in modes)
    html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; img-src 'self' file:">
<link rel="icon" href="data:,"><title>逐线检查 · 图文资料</title><style>
body{font:16px/1.65 system-ui,sans-serif;color:#152d42;background:#f3f6f8;margin:3vw auto;padding:0 16px;max-width:1150px}
section{overflow:auto;border:1px solid #d1dfe6;border-radius:12px}table{background:white;border-collapse:collapse;width:100%;min-width:760px}
thead th{background:#13384d;color:white}th,td{padding:14px;border-bottom:1px solid #d5e1e6}
th:first-child{width:53%;text-align:left}td{text-align:center}details,p{font-weight:400}
summary{cursor:pointer;color:#006756}strong{display:block;color:#985307;font-size:14px}
div{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
figure{margin:0;border:1px solid #e3eaed;padding:8px}img{width:100%;height:160px;object-fit:contain}
figcaption{font-size:13px;overflow-wrap:anywhere}</style><body>
<small>China2Go　/　独立 Beta　/　资料检查</small><h1>每条线路能展示哪些图片？</h1>
<p>表中数字为该模式介绍包内可取出的图片数量。横线表示没有取出图片，仍可能有文字或可按需展示的素材。
展开线路查看直接关联原图，含介绍包外素材。图片按索引排列，不表示发送顺序。</p>
<p>英文桃花私人团与澳洲中文拼团分开核对。中文产品的英文地图不能证明英文私人团提供同样安排。</p>
"""
    html+=f'<p>{len(rows)} 个产品 · 直接关联 {len(checked)} 张不同图片 · 本地候选 {report["digest"][:12]} · 业务日期 2026-12-12</p>'
    html+='<section><table><thead><tr><th>线路与原图</th>'+headers+'</tr></thead><tbody>'
    html+=''.join(r[2] for r in sorted(rows))+'</tbody></table></section>'
    html+='<p>本机只读检查，图片依赖本地素材目录。文件完整、关联存在和业务适用需分别判断。未连接客户，未发布。</p></body></html>'
    (folder/'逐线图片核对.html').write_text(html,encoding='utf8')


if __name__=='__main__':
    build(WORK/'media-candidate',Path(__file__).resolve().parents[1]/'data/blobs')
