"""Developer report. Revalidate the private request bodies before counting visibility.
Counts are provider requests, not customer turns, adherence or conversions.
"""
from collections import Counter, defaultdict
from html import escape

from scripts.advisor_transfer_view import collect
from scripts.advisor_supplement_view import MARKET, NODES, AMENDMENT, DIGEST, WORK, snapshot, verify, read


def collect_groups():
    report = collect()
    for chat in report['chats']:
        for branch in chat['nodes']:
            label = f"固定节点 #{chat['id']} · {branch['focus']} · {branch['variant']}"
            yield '节点', label, [r for t in branch['turns'] for r in t.get('requests', [])]
        yield '连续', f"连续演练 #{chat['id']}", [
            r for turn in chat['trial']['turns'] for r in turn.get('requests', [])]
    for market, cases, folder, snap in (
            (True, MARKET, WORK/'flash/market', snapshot(WORK/'flash/trial/candidate.json', DIGEST)),
            (False, NODES, WORK/'delivery', snapshot(WORK/'delivery/candidate.json', AMENDMENT))):
        for key in cases:
            directory = folder/key
            dialogue, stamp, _, count = verify(directory, key, snap, market)
            calls = ([r for row in dialogue for r in row['requests']] if market
                     else read(directory/'result.json')['requests'])
            if len(calls) != count:
                raise ValueError('Request evidence drift')
            yield ('台湾' if market else '修订'), (stamp+' · '+cases[key][0]), calls


def build():
    original = snapshot(WORK/'flash/trial/candidate.json', DIGEST)
    revised = snapshot(WORK/'delivery/candidate.json', AMENDMENT)
    examples = original['config']['advisor_examples']
    if examples != revised['config']['advisor_examples']:
        raise ValueError('Do not mix demonstration sets')
    refs = {e['situation']:e for e in examples if e['mode']=='sales'}
    if len(refs) != sum(e['mode']=='sales' for e in examples):
        raise ValueError('Ambiguous scenario names')
    groups = defaultdict(Counter)
    receipts = defaultdict(Counter)
    for group, label, calls in collect_groups():
        for call in calls:
            title = call.get('illustration')
            groups[group]['请求'] += 1
            if not title:
                continue
            if title not in refs:
                raise ValueError('Example in a different mode')
            key = ('sales',title)
            groups[group]['主动' if call['explicit'] else '自动'] += 1
            receipts[key][group+' · '+label] += 1
            if group != '修订':
                groups['主版本示范'][title] += 1
    main = groups.pop('主版本示范')
    seen = sum(e['evidence'][0]['source_id']=='advisor-field-practice-20261216.json' for e in map(refs.get,main))
    print(dict(groups), len(main), seen)
    parts = ['''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>顾问示范 · 请求核对</title>
<style>
body{background:#f4f7f7;color:#15313b;font:16px/1.65 system-ui;margin:20px auto;max-width:840px;padding:0 14px 50px;overflow-wrap:anywhere}
h1{font-size:25px;margin:6px 0}p{margin:8px 0}article,details{padding:14px;background:white;margin:10px 0;border:1px solid #dde6e4;border-radius:14px}
summary{cursor:pointer;font-weight:600}small{color:#546970;font-size:14px}strong,b{color:#006952}
blockquote{white-space:pre-wrap;background:#e3f6eb;border-radius:10px;padding:12px;margin:8px 0}
a{color:#056d64} .missing{color:#92500b}button{cursor:pointer;font:inherit;border:1px solid #699796;background:white;border-radius:8px;padding:4px 10px}
</style><body><small>CHINA2GO　/　开发核对　/　2026.12.16</small><h1>哪些经验真的给模型看过？</h1>''',
             f'<p>主候选共 {len(examples)} 条示范。有效演练实际载入 {len(main)} 条，其中 {seen} 条来自新增示范。一次回答可能调用模型多次。</p>',
             '<p>下方绿底是教学示范。查看顾问真实生成的消息，请打开 <a href="顾问对照.html">完整对照</a> 或 <a href="补充复测.html">补充复测</a>。</p>',
             '<article><b>分别核对自动展示和主动读取</b>']
    for label, counts in groups.items():
        parts.append(f"<p>{label} · {counts['请求']} 次请求，自动带入 {counts['自动']} 次，主动读取后带入 {counts['主动']} 次</p>")
    parts.append('''<small>节点、连续、台湾采用 13a9fdfa，修订采用 0d471e6a。仅含已核验的开发演练，去掉早期校准及中断重试前的片段。看到示范不能证明顾问正确采用。没有示范仍可能带有方法。</small></article>
<button onclick="document.querySelectorAll('details').forEach(d=>d.hidden=false)">全部示范</button>
<button onclick="document.querySelectorAll('details').forEach(d=>d.hidden=!d.classList.contains('missing'))">两版均未见</button>''')
    for e in examples:
        counts = receipts[e['mode'], e['situation']]
        scope = [e['mode'], e.get('market',''),*e.get('product_ids',[])]
        region = escape(' · '.join(filter(bool, scope)))
        stat = f'共 {sum(counts.values())} 次' if counts else '暂无本组实测'
        parts.append(f"""<details class="{'hit' if counts else 'missing'}"><summary>{escape(e['situation'])}
<br><small>{region}　{stat}</small></summary>
<p>{escape(e.get('help',''))}</p><blockquote>{escape(e['sample'])}</blockquote>
<p>相邻情境　{escape(e['contrast'])}</p>""")
        for label,n in counts.items():
            parts.append(f'<small>{escape(label)}　× {n}</small><br>')
        parts.append('</details>')
    out = WORK/'示范核对.html'
    out.write_text(''.join(parts)+'</body></html>',encoding='utf8')
    return out


if __name__ == '__main__':
    print(build())
