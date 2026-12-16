"""Review the same guests across development runs. No model, network or live writes."""
from collections import Counter, defaultdict
from hashlib import sha256
from html import escape
from pathlib import PureWindowsPath
from urllib.parse import quote
import json


def code_fingerprint(folder, manifest):
    """Different runtime code can act on an identical configuration digest."""
    hashes = {}
    root = (folder / 'frozen-source').resolve(strict=True)
    for name, expected in manifest['files'].items():
        path = PureWindowsPath(name)
        if path.is_absolute() or '..' in path.parts or not path.parts:
            raise ValueError('Unexpected source path')
        if path.parts[0] not in {'beta', 'scripts', 'seed'}:
            continue
        source = root.joinpath(*path.parts).resolve(strict=True)
        if not source.is_relative_to(root) or sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError('Frozen source differs from the replay manifest')
        if path.parts[0] == 'beta':
            hashes[path.as_posix()] = expected
    if not hashes:
        raise ValueError('No runtime in the frozen release')
    return sha256(json.dumps(hashes, sort_keys=True).encode()).hexdigest()


def evidence_status(attempts):
    # Never combine earlier builds or select only the best rerun per case.
    if not attempts:
        raise ValueError('No evidence')
    batch = max(a['cohort'] for a in attempts)
    cohort = [a for a in attempts if a['cohort'] == batch]
    if len({(a['version'], a.get('code')) for a in cohort}) != 1:
        raise ValueError('Mixed release in a single development cohort')
    completed = [a for a in cohort if a['grade']!='中断' and a.get('observed')]
    ids = {a['cid'] for a in completed}
    # These are absence checks only. A complete matrix still needs a separate
    # language-balanced review, blind set and business sign-off.
    stops = []
    if any(a['grade']=='不可接受' for a in cohort):
        stops.append('出现不可接受的回复')
    if len(completed) < len(cohort):
        stops.append('有中断或未观察尾段的尝试')
    multi = {a['cid'] for a in completed if a['metrics'].get('guest',0)>=2}
    if len(ids)<40:
        stops.append('完整场景未达 40 组')
    if len(multi)<12:
        stops.append('多轮场景未达 12 组')
    reviewed = Counter(a['grade'] for a in completed)
    if (reviewed['可用'] + reviewed['可润色']) * 10 < 9 * len(completed):
        stops.append('整段可用占比低于 90%')
    return {'cohort':batch, 'completed_unique':len(ids), 'multi_unique':len(multi),
            'complete_attempts':len(completed),'full_attempt_grades':dict(reviewed),
            'development_stops':stops, 'independent_acceptance':'not_assessed'}


STYLE = """
.matrix{margin:12px 0 20px;color:#415552}
.matrix .case{display:grid;grid-template-columns:minmax(160px,1.5fr) repeat(var(--n),1fr);
align-items:center;gap:5px;padding:4px 0;border-top:1px solid #dbe3e2}
.matrix .case a,.matrix .case span{padding:7px 2px;text-align:center;font-size:14px;border-radius:7px}
.matrix a{border:1px solid #c2dad4;background:#e8f6ed;color:#185c44}
.matrix .case .v1{background:#edf5fc;border-color:#d1e3f0;color:#21517b}
.matrix .case .v2{background:#fff0dc;border-color:#f7d39c;color:#8b4816}
.matrix .case .v3{background:#ffebe8;border-color:#e9c1bb;color:#96281e}
.matrix .case .v4{background:#e8ebeb;border-color:#d5dcdc;color:#42555b}
.matrix .case a:hover{border-color:#143e42}
.matrix .case i{font-size:14px;font-style:normal;margin-left:4px}
.matrix .head{border:0;padding:0}.matrix .tiny{display:none}
@media(max-width:730px){.matrix .case{grid-template-columns:repeat(var(--n),1fr)}
.matrix .case div{grid-column:1/-1}.matrix .wide{display:none}.matrix .tiny{display:inline}
.matrix .case i{font-weight:600}.matrix .head{position:sticky;top:0;background:#f6f6f1;z-index:2}}
"""


TOPICS = {870:'和朋友商量',1674:'改期与回程',1908:'误点后要求停止',1813:'包团与报价',
          1594:'长辈行走不便',1535:'重复入口与小费',1979:'嫌贵想找朋友',
          1658:'独旅与慢游',1276:'北京自选住宿',1468:'想先看看'}
LABELS = ('可用','可润色','影响接待','不可接受','中断')
SHORT = ('可用','润色','受阻','错误','中断')


def matrix(attempts):
    historical = [a for a in attempts if a['historical']]
    if not historical:
        return ''
    status=evidence_status(attempts)
    summary = '、'.join(status['development_stops']) or '仍须独立验收'
    batches = sorted({a['cohort'] for a in historical})
    by_case = defaultdict(list)
    for a in historical:
        by_case[(a['cid'],a['cohort'])].append(a)
    out=['<h2>同一位客户，换版本后还会出错吗？</h2>',
         '<p>点任一结果，直接看该次完整记录。空格表示这次未跑。各轮都有机会再犯错，一次答对不能抹掉同版的失败。</p>',
         f'<div class="matrix" style="--n:{len(batches)}"><div class="case head"><div>历史客户</div>',
         *[f'<span>{escape(b.upper())} 版</span>' for b in batches], '</div>']
    for cid in sorted({a['cid'] for a in historical},
                      key=lambda i:list(TOPICS).index(i) if i in TOPICS else len(TOPICS)+i):
        out.append(f'<div class="case"><div><b>#{int(cid)}</b><i>{escape(TOPICS.get(cid,"咨询"))}</i></div>')
        for b in batches:
            attempts_here=by_case[cid,b]
            if not attempts_here:
                out.append('<span aria-label="未运行">—</span>')
                continue
            links=[]
            for item in attempts_here:
                idx=LABELS.index(item['grade'])
                url='本轮顾问对照.html#'+quote(item['key'],safe='/')
                tip=escape(item['summary'])
                links.append(f'<a class="v{idx}" title="{tip}" href="{url}" '
                             f'aria-label="{cid} {escape(b)} {LABELS[idx]}">'
                             f'<em class="wide">{LABELS[idx]}</em><em class="tiny">{SHORT[idx]}</em></a>')
            out.append('<section style="display:grid;margin:0;gap:4px">'+''.join(links)+'</section>')
        out.append('</div>')
    out.append('</div><small>可用和润色均可接受。受阻表示影响接待，错误表示不可接受。中断保留实际记录，不计成顾问回答错误。'
               '开发复核由助手逐段作出，未代表业务签字。</small>')
    out.append(f'<p><b>{escape(status["cohort"].upper())} 版仍未通过独立验收</b>　{escape(summary)}。'
               '同一版本的历史会话与专项场景分开列示。</p>')
    return ''.join(out)
