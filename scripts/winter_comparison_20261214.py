"""Build local review pairs from the same inbound messages. Never align unrelated follow-ups."""
from html import escape
from scripts.winter_report_20261213 import WORK, read

CASES = {900031:'同名线路报价', 1535:'小费如何收取', 910010:'雪乡过夜及回程',
         900026:'机票范围', 900032:'原平台看资料', 1674:'日期更正及交接',
         870:'朋友同行与分房', 900023:'八日珠峰安排'}


def group(log):
    rows = {}
    index = 0
    background = 0
    for turn in log['dialogue']:
        if turn.get('input'):
            index += 1
            background = 0
        else:
            background += 1
        rows[index,background] = turn
    return rows


def answer(turn):
    if not turn:
        return '<article>本轮无记录</article>'
    text = turn.get('output') or {'wait':'等待，未发消息','handoff':'转交接'}.get(
        turn.get('terminal_action'), '无附加文字，详见图文记录')
    trace = []
    for item in turn['tool_evidence']:
        args, result = item['arguments'], item['result']
        if item['name']=='present':
            if result.get('status')!='success' or result.get('already_presented'):
                continue
            product = ', '.join(args.get('ids') or [])
            trace.append(f"{args.get('kind','')} {product}")
        elif item['name']=='quote':
            trace.append('核价 '+str(args.get('product_id','')))
    return '<article><p>'+escape(str(text))+'</p><small>'+escape(' · '.join(trace))+'</small></article>'


def compare():
    folders = [WORK/'continuation'/label for label in ('consult','fix')]
    manifests = [read(p/'manifest.json') for p in folders]
    assert manifests[0]['model_spec']==manifests[1]['model_spec']
    grades = [read(p/'assessment.json') for p in folders]
    links, parts = [], []
    for cid, title in CASES.items():
        paths = [sorted((p/'D').glob(f'{cid}-B-*.json')) for p in folders]
        # Compare the first complete tape per side. Keep partial runs in the full reports.
        def sample(files):
            for f in files:
                row = read(f)
                if row.get('customer_tape_complete') and row.get('tail') and not row.get('failure'):
                    return f.stem,row
            return files[0].stem,read(files[0])
        keys,logs = zip(*(sample(files) for files in paths))
        assert all(log['digest']==m['digest'] for log,m in zip(logs,manifests))
        assert logs[0]['case']['turns']==logs[1]['case']['turns']
        links.append(f'<a href="#c{cid}">{title}</a>')
        origin = '脱敏历史输入' if cid<900000 else '设计场景'
        parts.append(f'<section id="c{cid}"><h2>{title} <small>{cid} · {origin}</small></h2>')
        parts.append('<div>'+''.join('<article><strong>'+label+' · '+escape(key)+'</strong><p>'+escape(g[key])+'</p></article>'
             for label,g,key in zip(('原候选','修正候选'), grades,keys))+'</div>')
        grouped = [group(log) for log in logs]
        for pos in sorted(set(grouped[0]) | set(grouped[1])):
            rows = [x.get(pos) for x in grouped]
            inputs = {t['input'] for t in rows if t and t.get('input')}
            assert len(inputs)<=1
            heading = f'第 {pos[0]} 轮　'+next(iter(inputs)) if inputs else '模拟跟进 · 两版评估时点可能不同'
            parts.append('<h3>'+escape(heading)+'</h3><div>'+''.join(answer(t) for t in rows)+'</div>')
        parts.append('</section>')
    html = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>接待复测 · 对照</title>
<meta name="viewport" content="width=device-width,initial-scale=1"><style>
body{max-width:1120px;margin:auto;padding:24px;background:#f4f6f8;color:#1d3340;font:16px/1.6 system-ui}
nav{display:flex;gap:8px;flex-wrap:wrap}a{color:#00675d;text-decoration:underline;text-underline-offset:4px;padding:6px}
section{padding:10px 0 28px;border-bottom:1px solid #bbcbce}h1{font-size:27px}small{color:#516577;font:14px system-ui}
div{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}article,h3{background:white;border-radius:10px;padding:14px;overflow-wrap:anywhere}
article+article{background:#e0f3ee}p,h3{white-space:pre-wrap;margin:6px 0}h3{background:#e1e7ed;font-size:16px;font-weight:500;margin:15px 0 7px}
@media(max-width:670px){div{display:block}article{margin-bottom:6px}body{padding:12px}}</style>
<h1>同一句客户问题，两版接待如何回应</h1>
<p>白色为原候选，绿色为修正候选。以下优先对照各版本首次完整运行的回复正文，中断记录见完整图文，工具行标出展示与核价对象。产品编号仅供内部核查。历史输入固定，客人后续发言不能当作对新回答的反馈。八组问题用于定位缺陷，不计入新的通过率。</p>
<p>查看完整图文　<a href="顾问接待复盘-consult.html">原候选</a><a href="顾问接待复盘-fix.html">修正候选</a></p>
<p>雪乡案例右栏发现的车型范围问题，另见之后的 <a href="顾问接待复盘-focus.html">哈尔滨四组复测</a> 及 <a href="顾问接待复盘-card.html">车型卡片复核</a>。专项复测未覆盖全部场景。</p>"""
    dest = WORK/'顾问接待复测对照.html'
    dest.write_text(html+'<nav>'+''.join(links)+'</nav>'+''.join(parts)+'</html>',encoding='utf8')
    print(len(parts),dest.name)


if __name__=='__main__':
    compare()
