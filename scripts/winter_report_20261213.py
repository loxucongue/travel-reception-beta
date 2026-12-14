"""Local review only. Render the actually recorded turns and receipts, no remote dependencies."""
from collections import Counter
from html import escape
from hashlib import sha256
from math import ceil
from pathlib import Path
from scripts.harbin_catalog_20261213 import WORK, ROOT, read, write


def pct(values,q):
    return round(sorted(values)[ceil(q*len(values))-1],1) if values else '—'


def report(path, *, output_path=None):
    entries=[]
    times=[]
    total=[]
    calls=0
    counts=Counter()
    reviews=read(path.parent/'assessment.json') if (path.parent/'assessment.json').exists() else {}
    materials={m['id']:m for m in read(path/'catalog.json')['materials'] if m['status']=='approved'}
    codes={v['sha256']:k for k,v in read(WORK/'sources.json')['media'].items()}
    def photo(mid):
        item=materials.get(mid,{})
        digest=item.get('sha256','')
        asset=ROOT/'data/blobs'/digest
        if not asset.is_file() or sha256(asset.read_bytes()).hexdigest()!=digest:
            return '<b>文件缺失或校验失败</b>'
        title=escape(codes.get(digest,'')+' '+item['caption'])
        return f'<figure><img loading="lazy" alt="{title}" src="../../data/blobs/{digest}"><figcaption>{title}</figcaption></figure>'
    for f in sorted(path.glob('*-B-*.json')):
        log=read(f)
        key=f.stem
        rendered=[]
        evidence=Counter()
        for turn in log['dialogue']:
            m=turn.get('metrics') or {}
            inbound=bool(turn.get('input'))
            if inbound:
                counts['inbound']+=1
                rendered.append('<p class="in">'+escape(turn['input'])+'</p>')
                if m.get('first_effective_seconds') is not None:times.append(m['first_effective_seconds'])
                if m.get('total_seconds') is not None:total.append(m['total_seconds'])
            else:
                counts['background']+=1
                rendered.append('<small>模拟时钟推进 · 后台评估</small>')
            calls+=len(m.get('model_calls',[]))
            trace=[]
            for e in turn.get('tool_evidence',[]):
                result=e.get('result') or {}
                name=e['name']
                status=result.get('status','')
                kind=result.get('kind','')
                trace.append(escape(' '.join(str(a) for a in [name,kind,status] if a)))
                if name!='present' or status!='success' or result.get('already_presented'):continue
                evidence[kind or 'other_present']+=1
                if kind=='introduction':
                    for item in result['items']:
                        if item['kind']=='material':
                            rendered.append(photo(item['material_id']))
                        else:
                            rendered.append('<p>'+escape(item['value'])+'</p>')
                for card in result.get('cards',[]):
                    if card.get('reason'):rendered.append('<p>卡片 · '+escape(card['reason'])+'</p>')
                    for mid in card.get('material_ids',[]):rendered.append(photo(mid))
            rendered.append('<p>'+escape(str(turn.get('output') or turn.get('terminal_action') or turn.get('job_status') or '未完成'))+'</p>')
            rendered.append('<small>'+escape(str(turn.get('job_status')))+' · '+str(round(m.get('total_seconds') or 0,1))+' 秒 · '+' → '.join(trace)+'</small>')
        complete=bool(log.get('customer_tape_complete') and log.get('tail'))
        counts['complete' if complete else 'incomplete']+=1
        counts.update(evidence)
        label='历史客户输入' if int(key.split('-')[0])<900000 else '设计场景'
        verdict=reviews.get(key,'未评定')
        check='已执行' if complete else '未跑完'
        entries.append(f'<details><summary>{key} · {label} · {check} · {escape(verdict)}</summary>'+''.join(rendered)+'</details>')
    stats=dict(counts,round_calls=calls,first_sample=len(times),total_sample=len(total),
               first50=pct(times,.5),first95=pct(times,.95),total50=pct(total,.5),total95=pct(total,.95))
    write(path.parent/'turn-summary.json',stats)
    html=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
    <title>接待演练复盘</title><style>body{{font:16px/1.55 system-ui;margin:auto;padding:24px;max-width:900px;background:#f3f6f6;color:#102e39}}
    details{{padding:14px 18px;background:white;border-radius:12px;margin:10px 0}}summary{{font-weight:bold;cursor:pointer}}p{{white-space:pre-line;max-width:80%;padding:12px;background:#f0f3f7;border-radius:10px}}p.in{{background:#d5f4e7;margin-left:auto}}small{{display:block;color:#546678;margin:12px 0}}figure{{display:inline-block;margin:4px;width:43%;vertical-align:top}}img{{width:100%;max-height:360px;object-fit:contain}}figcaption{{font-size:13px}}b{{color:#912}}</style>
    <h1>顾问接待演练 · {escape(path.parent.name)}</h1>
    <div>已执行 {counts['complete']} 份　未跑完 {counts['incomplete']} 份　客户输入 {counts['inbound']} 轮　后台评估 {counts['background']} 轮</div>
    <small>首个有效结果 P50 / P95 为 {stats['first50']} / {stats['first95']} 秒，整轮为 {stats['total50']} / {stats['total95']} 秒。仅计有计时的客户输入。<br>
    绿色为客户输入，灰色为候选答复和介绍文字。图片来自展示记录。摘要不还原所有收费明细卡。已执行只表示流程结束。历史后续输入沿用原会话，不能视为客户看过新答案后的真实反应。含内部演练资料，仅供本机复核。</small>
    {''.join(entries)}</html>'''
    dest=output_path or WORK/('顾问接待复盘-'+path.parent.name+'.html')
    dest.write_text(html,'utf8')
    print(path.parent.name,stats)


if __name__=='__main__':
    for phase in ('pilot','validation','continuation'):
        for target in sorted((WORK/phase).glob('*/D')):
            if (target/'manifest.json').exists():
                report(target)
