"""Render the verified Taiwan-entry exercises and independent follow-up nodes locally.

Run with python -m scripts.advisor_supplement_view. No live provider or database.
"""
from hashlib import sha256
from html import escape
from pathlib import Path
import json

from beta.config import digest
from scripts.advisor_coaching_coverage import checked_input
from scripts.advisor_dialogue_nodes import BRANCHES, _baseline
from scripts.advisor_market_trial import DESIGNED, SOURCES, inputs
from scripts.advisor_transfer_trial import DIGEST, TAPES, WORK, read
from scripts.replay_chat import ROOT, replay

AMENDMENT = '0d471e6a67c815b90eff64c48d171ef85f52300d1a8df57bbfec60519f03f7f9'
MARKET = {
    '1276': ('北京 · 自订酒店', '严重错误', '第 2 轮搜索混入西藏问答，第 3 轮又读取了其中的「可自订酒店」条目，误当北京条件。北京能否自订、指定五星酒店均须另核。第 4 轮关于距离的描述也缺少依据。'),
    '1535': ('桃花 9 日 · 两位同行', '有进展', '重复的线路文字来自同一条历史输入。只展示一套介绍，接着给两人适用的参考价。小费未确认，没有自行补数字。'),
    'fare': ('林芝 8 日 · 询价', '可精简', '给出了日期和团费。客户只问价格，仍先展示两张图片，可以更直接。与下一条对照看。'),
    'only': ('同线路 · 明确不要图', '符合预期', '在原询价后补充不要图片和行程。回复保留报价，没有展示额外图片。'),
    'spring': ('桃花 · 两种天数都行', '符合预期', '先介绍 11 天，随后解释 9 天少了哪些行程。客户尚未表示选定。'),
    'short': ('桃花 · 最多九天', '符合预期', '保留不上珠峰和最多九天两个限制，直接展示 9 天行程，区分参考日期与实际名额。'),
}
NODES = {
    '1594-3': ('长辈行走不便', '有进展', '说对了第 8 天参观和当晚住宿，未替长辈判断适行。对实际步行强度和可调整项目仍需核实。'),
    '1979-3': ('团费与高铁', '有进展', '同一轮先展示报价，再回答成都到林芝的高铁问题。两人、三人同价有条件。出发日期和自行安排交通的表述仍偏绝对。'),
    '1468-4': ('三人先参考', '仍需打磨', '提出整理资料再邀请联系，抓住了保存资料的机会。不过没有证据确认另外两人是朋友，三位符合人数范围也不能据此确定能报名。'),
    '1658-2': ('江南独旅 · 想放松', '仍需打磨', '先聊乌镇和园林，没有抢先讲房差。开门前能否游览缺少依据，末尾问了两件事。这一轮无法检验后续沉默跟进。'),
    '870-5': ('朋友还在考虑', '有进展', '先提出帮忙整理图文，减轻转发负担，再邀请一次。仍可以少解释几句。下两条只改变之前的联系状态。'),
    '870-5-declined': ('朋友考虑 · 已拒绝', '符合预期', '继续在原渠道提供整理服务，没有再次向客户索取联系方式。'),
    '870-5-invited': ('朋友考虑 · 已邀请', '符合预期', '可以继续提供实际帮助，未重复邀联。这两条反例均人为插入了一条前文。'),
}


def snapshot(path, expected):
    snap = read(path)
    if (snap['digest'] != expected or digest({k: v for k, v in snap.items() if k != 'digest'}) != expected
            or snap['model_spec']['model'] != 'deepseek-flash' or snap['trial_only'] is not True):
        raise ValueError('Unverified configuration')
    return snap


def check_row(folder, row, snap, calls, market):
    if (row['job_status'] != 'completed' or row.get('error') or row['metrics'].get('sent')
            or not calls or len(calls) != len(row['metrics']['model_calls'])
            or any(x['result'].get('sent') or x['result'].get('delivery_confirmed') for x in row['tool_evidence'])):
        raise ValueError('Unexpected or incomplete rehearsal')
    prefix = f"wire-{row['source_turn']}-" if market else 'wire-'
    for i, call in enumerate(calls, 1):
        body = read(folder / f'{prefix}{i}.json')['body']
        if (body['model'] != 'deepseek-flash' or checked_input(body, snap) != call
                or market != ('entry_market_style' in body['messages'][0]['content'])
                or (i == 1 and not body['messages'][-1]['content'].endswith(row['input']))):
            raise ValueError('Request evidence does not match the recorded turn')


def verify(folder, key, snap, market):
    data = read(folder/'result.json')
    if data['digest'] != snap['digest']:
        raise ValueError('Mismatched candidate')
    if market:
        dialogue = data['dialogue']
        if (data['key'] != key or data['market'] != 'tw' or data['mode'] != 'sales'
                or data['designed'] != (key in DESIGNED)
                or (key.isdigit() and data['source_sha256'] != SOURCES[int(key)])
                or [(r['input'], r['business_time']) for r in dialogue] != inputs(key)):
            raise ValueError('Unexpected market inputs')
        stamp = '设计问题' if data['designed'] else f'#{key} · 历史输入'
        setup = ''
    else:
        a, b, *extra = key.split('-')
        cid, turn, variant = int(a), int(b), extra[0] if extra else 'original'
        row = data['row']
        _, text, when = _baseline(TAPES[cid], turn, snap, variant)
        if ((data['case'], data['turn'], data['variant']) != (cid, turn, variant)
                or (row['source_turn'], row['input'], row['business_time']) != (turn, text, when)
                or sha256(TAPES[cid].read_bytes()).hexdigest() != data['source_sha256']
                or row['source_sha256'] != data['source_sha256']):
            raise ValueError('Unreviewed history')
        stamp = f'#{cid} · 第 {turn} 轮 · ' + ('合成反例' if extra else '固定历史输入')
        setup = ''
        if extra:
            role, content = BRANCHES[variant]
            part = row['synthetic_branch']
            if (part['role'], part['content'], part['synthetic']) != (role, content, True):
                raise ValueError('Unexpected branch')
            setup = '前文模拟' + ('客户' if role == 'user' else '顾问') + '说「' + content + '」'
        elif row.get('synthetic_branch'):
            raise ValueError('Unexpected synthetic history')
        dialogue = [row]
    count = 0
    for i, row in enumerate(dialogue, 1):
        if market and row['source_turn'] != i:
            raise ValueError('Turn order changed')
        calls = row['requests'] if market else data['requests']
        check_row(folder, row, snap, calls, market)
        count += len(calls)
    if len(list(folder.glob('wire-*.json'))) != count:
        raise ValueError('Unassigned provider request')
    return dialogue, stamp, setup, count


def bubble(item):
    if 'image' in item:
        return f'<button class="photo"><img data-id="{item["image"]}" alt="查看线路图片"></button>'
    if 'prices' in item:
        rows = []
        for price in item['prices']:
            unit = ' / 人' if price['unit'] == 'person' else ''
            amount = escape(f"{price['currency']} {price['amount']}{unit}")
            dates = escape('、'.join(price['dates']))
            rows.append(f'<b>{amount}</b><small>{escape(price["type"])} · 适用日期</small>{dates}')
        return '<div class="card">参考报价节选 · 非实时库存<hr>' + '<hr>'.join(dict.fromkeys(rows)) + '</div>'
    return '<div class="msg">' + escape(item['text']) + '</div>'


def build():
    images, sections, options = {}, [], []
    calls = 0
    for market, cases, folder, snap in (
            (True, MARKET, WORK/'flash/market', snapshot(WORK/'flash/trial/candidate.json', DIGEST)),
            (False, NODES, WORK/'delivery', snapshot(WORK/'delivery/candidate.json', AMENDMENT))):
        scope = '台湾入口 · 13a9fdfa' if market else '独立修订 · 0d471e6a'
        context = ('入口指定台湾市场，未据此推断国籍。只回放客户输入，不含定时跟进。' if market else
                   '沿用脱敏历史前文，未指定台湾入口。仅复测本轮，未重跑完整会话。')
        options.append(f'<optgroup label="{scope}">')
        for key, (title, verdict, review) in cases.items():
            dialogue, stamp, setup, n = verify(folder/key, key, snap, market)
            calls += n
            materials = {a['id']: a for a in snap['catalog']['materials']}
            tape = dict(dialogue=dialogue, customer_tape_complete=True, tail=True)
            turns = replay(tape, images, materials, ROOT/'data/blobs')
            options.append(f'<option value="{key}">{stamp}　{title}</option>')
            color = 'risk' if key == '1276' else 'review'
            parts = [f'<article id="c{key}" hidden><small>{scope}　{stamp}</small><h2>{title}</h2>',
                     f'<aside class="{color}"><strong>{verdict}</strong>{review}</aside>',
                     f'<small>{context}</small>']
            if setup:
                parts.append(f'<aside>{escape(setup)}</aside>')
            for i, t in enumerate(turns, 1):
                parts.append(f'<center>{t["at"]}　客户</center><div class="msg guest">{escape(t["guest"])}</div>')
                if key == '1276' and i == 3:
                    parts.append('<aside class="risk">下方自订酒店说法误用了西藏资料，不能作为北京政策。</aside>')
                parts.append('<small>顾问 · 演练</small>')
                parts.extend(bubble(item) for item in t['items'])
                if t.get('event'):
                    parts.append(f'<center>{escape(t["event"])}</center>')
            parts.append('<small>仅供开发复核 · 未发给真实客户</small></article>')
            sections.extend(parts)
        options.append('</optgroup>')
    output = WORK/'补充复测.html'
    output.write_text(HEAD + ''.join(options) + NAV + ''.join(sections)
                      + '<script>const photos=' + json.dumps(images) + JS, encoding='utf8')
    print(output, len(MARKET)+len(NODES), calls, len(images))


HEAD = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; script-src 'unsafe-inline'; style-src 'unsafe-inline'">
<title>补充复测 · China2Go</title>
<style>
*{box-sizing:border-box}body{max-width:550px;margin:auto;background:#eef3f4;color:#16343b;font:15px/1.65 system-ui,sans-serif}
header{position:sticky;top:0;background:#fff;padding:12px 14px;border-bottom:1px solid #ccdada}
nav{display:flex;gap:8px;margin-top:8px}select,button{font:inherit;min-width:0;padding:7px;border:0;border-radius:9px;color:#124e46;background:#edf5f4}
select{flex:1}button{cursor:pointer;min-width:42px;background:#116b60;color:white}button:disabled{opacity:.42}
small,center{display:block;color:#526873;font-size:13px;margin:12px 0 6px}center{margin-top:24px}
article{padding:4px 16px 48px}h2{margin:6px 0 14px;font-size:21px}
aside,.card,.msg{padding:12px 15px;border-radius:13px;background:#fff;margin:6px 0;overflow-wrap:anywhere}
aside{background:#fff6db;font-size:14px}strong{padding-right:8px}.risk{background:#ffe4df;color:#932d22}.review{background:#dfeee9}
.msg,.card{width:fit-content;max-width:90%;white-space:pre-wrap;border-radius:4px 14px 14px 14px}
.guest{background:#c7f0e0;margin-left:auto;border-radius:14px 4px 14px 14px}
.card{font-size:13px}.card b{display:block;color:#116b60;font-size:20px}hr{border:0;border-bottom:1px solid #d8e6e4}
.photo{display:block;padding:0;overflow:hidden;margin:8px 0}.photo img{width:min(69vw,300px);max-height:310px;object-fit:contain;display:block;background:white}
dialog{background:none;border:none;padding:0}dialog::backdrop{background:#09252ada}dialog img{max-width:94vw;max-height:82vh}dialog button{display:block;margin:auto}
</style><header><b>China2Go　补充复测</b>　<span id="count"></span>
<nav><button id="prev" aria-label="上一组">‹</button><select id="cases" aria-label="选择对话">"""
NAV = """</select><button id="next" aria-label="下一组">›</button></nav></header>
<dialog><img alt="已展示图片"><button>关闭</button></dialog>"""
JS = """
const sel=document.querySelector('#cases'), modal=document.querySelector('dialog');
function show(){
 const id='c'+sel.value,i=sel.selectedIndex;
 document.querySelectorAll('article').forEach(a=>a.hidden=a.id!==id);
 document.querySelectorAll('#'+id+' img').forEach(pic=>pic.src=photos[pic.dataset.id]);
 document.querySelector('#count').textContent=(i+1)+' / '+sel.length;
 document.querySelector('#prev').disabled=i===0;
 document.querySelector('#next').disabled=i+1===sel.length;
 window.scrollTo(0,0)
}
sel.onchange=show;
document.querySelector('#prev').onclick=()=>{sel.selectedIndex--;show()};
document.querySelector('#next').onclick=()=>{sel.selectedIndex++;show()};
document.querySelectorAll('.photo').forEach(b=>b.onclick=()=>{modal.querySelector('img').src=b.firstChild.src;modal.showModal()});
modal.onclick=()=>modal.close();show()
</script></html>"""


if __name__ == '__main__':
    build()
