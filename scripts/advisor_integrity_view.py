"""Rebuild private continuous comparisons, including failed attempts. No live calls."""
from hashlib import sha256
import json

from scripts import advisor_transfer_view as template, advisor_supplement_view as market
from scripts.advisor_quality_cycle import WORK, ROOT, cases
from scripts.advisor_integrity_checks_view import (
    attempt_paths, batch_folders, checked_note, customer_done, redact,
    validate_dialogue, verified_batch,
)
from scripts.advisor_coaching_coverage import rows, by_turn
from scripts.tibet_compare_20261216 import branch

view = template.view
BEFORE = ROOT/'private/advisor-transfer-20261216/flash'
OLDER = ROOT/'private/sales-acceptance-20261215'
TITLES = {**view.TITLES, 1813: ('西藏 · 包团与留资',3), 1674: ('火车进藏 · 改口与回程',6),
          1495: ('出发窗口',2)}
SOURCES = {870:'trial',1658:'trial',1594:'trial',1979:'trial',1468:'reconnect'}


def display_text(value, field=''):
    # Never rewrite hashes, image keys, times or technical identifiers.
    if isinstance(value, dict):
        return {k: display_text(v, k) for k,v in value.items()}
    if isinstance(value, list):
        return [display_text(v, field) for v in value]
    if isinstance(value, str) and field in {
        'text', 'guest', 'inputs', 'title', 'example', 'help', 'contrast', 'illustration',
        'summary', 'review', 'scope', 'origin', 'automatic', 'events', 'batch',
    }:
        return redact(value)
    return value


def completed_before_budget_stop(tape, snap, directory):
    """Verify the completed prefix only. Keep the full attempt failed for grades and totals."""
    last = tape['dialogue'][-1] if tape['dialogue'] else {}
    if not (tape.get('failure') and tape.get('customer_tape_complete')
            and 'input' not in last and last.get('job_status') == 'failed'
            and last.get('error') == 'BudgetExhausted: Model budget exhausted; no request sent'
            and not (last.get('metrics') or {}).get('model_calls')):
        return {}
    wires = rows(directory)
    prefix = {k:v for k,v in tape.items() if k not in ('failure','pending')}
    prefix['dialogue'] = tape['dialogue'][:-1]
    sent = sum(len((r.get('metrics') or {}).get('model_calls', [])) for r in prefix['dialogue'])
    # The request recorder runs before budget reservation. Never show a prepared
    # but unsent request as instructions actually delivered to the model.
    if len(wires) == sent + 1:
        prepared = wires[-1]
        fingerprint = sha256(json.dumps(prepared['body'],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        if (prepared['case'] != tape['label'] or prepared['turn'] != 'silence'
                or prepared['body_sha256'] != fingerprint):
            raise ValueError('Unexpected final request')
    elif len(wires) != sent:
        raise ValueError('Unexpected request count before interrupted timer')
    return by_turn(prefix, snap, wires[:sent])


def alternate(reason, earlier):
    if earlier is None:
        return dict(turns=[],batch=reason,kind='missing',count=0,stats={},digest='无',sha256='无')
    # Show a clearly named complete earlier development run, never a splice.
    return dict(earlier, batch=reason+'。对照采用较早开发批次 '+earlier['batch'].split(' · ')[0],
                turns=[{k:v for k,v in t.items() if k not in ('review', 'requests')} for t in earlier['turns']])


def previous(case, cache, images, earlier=None):
    """Keep the same historical customer words, and flag missing comparators."""
    cid = case['source_conversation_id']
    if cid in (1276,1535):
        folder = BEFORE/'market'/str(cid)
        if not (folder/'result.json').is_file():
            return alternate('缺少原台湾入口的演练记录', earlier)
        old = template.candidate(BEFORE/'trial/candidate.json', market.DIGEST)
        dialogue, *_ = market.verify(folder, str(cid), old, True)
        if (case.get('simulation_market') != 'tw' or case.get('mode') != 'sales'
                or [(r.get('input'),r.get('business_time')) for r in dialogue]
                != list(zip(case['turns'],case['turn_times'],strict=True))):
            return alternate('旧台湾入口的接待模式或客户输入不同', earlier)
        tape = dict(case=case, dialogue=dialogue, model_spec=old['model_spec'], digest=old['digest'])
        result = branch(tape, case, {m['id']:m for m in old['catalog']['materials']},
                        images, ROOT/'data/blobs')
        result.update(batch='旧台湾入口 · 仅客户轮，不含定时跟进',digest=old['digest'],
                      sha256=sha256((folder/'result.json').read_bytes()).hexdigest())
        return result
    if cid in SOURCES:
        p = BEFORE/SOURCES[cid]/'D'/f'{cid}-B-1.json'
    elif cid in (1908,1781,1813,379,1495):
        p = OLDER/('sales' if cid in (1908,1781) else 'risk')/'trial/D'/f'{cid}-B-1.json'
    elif cid == 1674:
        return alternate('旧回放第 14 轮含模拟输入，不能直接对照', earlier)
    else:
        return alternate('缺少同一输入的旧版演练', earlier)
    if not p.is_file():
        return alternate('未找到旧版演练记录', earlier)
    tape = view.load(view.private(p))
    if tape['case'] != case:
        return alternate('旧记录的输入、时钟或接待条件不同', earlier)
    validate_dialogue(tape, case, str(cid))
    result = view.make_branch(view.private(p), case, cache, images)
    if result.get('failed') or result['kind']!='full':
        if earlier:
            return alternate('旧演练未完成', earlier)
        result['batch'] = '旧演练未完成，仅供参考'
    else:
        result['batch'] = '旧版同输入 · 独立演练'
    return result


def collect():
    approved = {c['source_conversation_id']:c for c in cases() if c['privacy_review']=='reviewed'}
    reviews = view.load(view.private(WORK/'reviews.json'))
    cache, images, chats, stats = {}, {}, [], {}
    earlier = {}
    for folder in batch_folders(WORK):
        manifest, synthetic, _ = verified_batch(folder)
        cohort = {c['source_conversation_id']:c for c in manifest['cases']}
        snap = view.load(folder/'candidate.json')
        for p in attempt_paths(folder):
            cid = int(p.stem.split('-')[0])
            if cid in synthetic:
                continue
            key = folder.name+'/'+p.stem
            if cid not in approved or cohort.get(cid)!=approved[cid]:
                raise ValueError('Not a reviewed development customer '+key)
            case = approved[cid]
            raw = view.private(p).read_bytes()
            tape = json.loads(raw)
            if tape.get('label') != p.stem or tape['model_spec'] != snap['model_spec']:
                raise ValueError('Mismatched experiment '+key)
            validate_dialogue(tape,case,key)
            trial = view.make_branch(view.private(p),case,cache,images)
            if (trial.get('state')=='结果未齐' or trial['digest']!=snap['digest']
                    or trial['sha256']!=sha256(raw).hexdigest()):
                raise ValueError('Mismatched or unfinished experiment '+key)
            review = checked_note(reviews.get(key),trial['sha256'],key,tape)
            grade = '执行中断' if trial.get('failed') else review.get('grade','未评')
            if trial.get('failed'):
                trial['summary']='执行中断。只保留实际取得的内容，不与重跑结果拼接。'
                prefix = completed_before_budget_stop(tape, snap, view.private(p.parent/'requests'/p.stem))
                if prefix:
                    if list(prefix) != [t['key'] for t in trial['turns'][:-1]]:
                        raise ValueError('Completed prefix trace mismatch')
                    for t in trial['turns'][:-1]:
                        t['requests'] = view.read_requests(prefix[t['key']],snap,case['mode'])
                    template.trace_examples(trial, snap, case['mode'])
            else:
                if trial['kind']!='full' or not customer_done(tape) or not tape.get('tail'):
                    raise ValueError('Incomplete historical conversation '+key)
                evidence = by_turn(tape,snap,rows(view.private(p.parent/'requests'/p.stem)))
                if list(evidence) != [t['key'] for t in trial['turns']]:
                    raise ValueError('Request trace mismatch')
                for t in trial['turns']:
                    t['requests'] = view.read_requests(evidence[t['key']],snap,case['mode'])
                template.trace_examples(trial, snap, case['mode'])
                stats[key] = dict(requests=sum(map(len,evidence.values())),
                                  examples=sum(bool(r['illustration']) for e in evidence.values() for r in e),
                                  turns=trial['count'],scheduled=trial['scheduled'],grade=grade)
            if review:
                view.add_review(trial, dict(summary=grade+' · '+review['summary'],
                                            turns=review['turns'],sha256=review['sha256']))
            label = folder.name.upper()+str(trial['number'])
            trial['batch'] = label+' · '+grade
            title,anchor = TITLES.get(cid,('历史咨询',1))
            chats.append(dict(key=key,id=f'{cid} · {label}',title=title+' · '+grade,focus=anchor,
                              inputs=list(map(view.redact,case['turns'])),history=view.history(case),
                              before=previous(case,cache,images,earlier.get(cid)),nodes=[],trial=trial))
            if not trial.get('failed'):
                earlier[cid]=trial
    if not chats:
        raise ValueError('No historical development trials')
    chats.sort(key=lambda c:(-ord(c['key'][0]),-c['trial']['number'],c['trial'].get('failed',False),
                             not c['id'].startswith('870 '),c['id']))
    chats = display_text(chats)
    return dict(release=chats[0]['trial']['digest'],chats=chats,images=images,
                highlight='顾问全程复核 · 开发演练',
                summary='按批次由新到旧排列，数字表示第几次尝试。点击开发点评跳到问题轮。沿用历史客户输入，配置可能有差异，无法代表客户看到新回答后的选择。'),stats


def render(report):
    page = template.render({})
    for source,replacement in (
        ('id="data">{}</script>','id="data">/*DATA*/</script>'),
        ('c.id===Number(e.target.value)','c.id===e.target.value'),
        ('c.id===870','c.id===data.chats[0].id'),
        ("setup(!trials||(nodeCount&&location.hash==='#fixed'));", '''chat=data.chats.find(c=>c.key===location.hash.slice(1))||null;
setup(false);'''),
        ("paint(panel,v,i)", """if(i===1&&v.batch)add(top,'span',v.batch,'flag');
 if(i===2)add(top,'span',v.batch,'flag');
 paint(panel,v,i)"""),
        ("let anchor=0;", """if(version.kind==='missing')event(screen,version.batch||'没有同一输入的旧版演练');
 let anchor=0;"""),
        ('<h1>销售顾问复测</h1>', '<h1>全程复核</h1>'),
        ('<title>销售顾问复测 · China2Go</title>', '<title>全程复核 · China2Go</title>'),
        ('2.0 前次演练','2.0 对照演练'),
        ("'上轮 Flash'", "'对照 Flash'"),
        ("'固定节点 '+nodeCount+' 个，连续演练 '+trials+' 段。包含已记录的失败或未完尝试。'",
         "'共 '+trials+' 次演练尝试，包含中断记录。批次字母越靠后，版本越新。'"),
        ('固定节点沿用上轮演练的历史前文，只重做选中轮次。模拟已邀请或已拒绝时，仅新版的前置条件改变。连续演练从头接待，保留实际定时跟进、等待和取消。',
         '各次演练均从头接待，定时跟进使用模拟时钟。'),
        ('固定节点中间列是该轮实际沿用的前文，连续演练中间列是上一批同一客户的独立演练，两者可能不同。',
         '中间列优先展示同输入旧版，若无法直接对照则注明原因。开发批次仅作参考，产品资料及接待配置可能不同。'),
        ("$('#cases').onchange=e=>show(group.find(c=>c.id===e.target.value));",
         '''$('#cases').onchange=e=>show(group.find(c=>c.id===e.target.value));
window.addEventListener('hashchange',()=>{
 const selected=group.find(c=>c.key===location.hash.slice(1));
 if(selected&&selected!==chat)show(selected);
});'''),
        (" chat=c;active=2;", " chat=c;active=2;if(location.hash!=='#'+c.key)location.replace('#'+c.key);"),

    ):
        if page.count(source)!=1:
            raise ValueError('Review shared phone template '+source)
        page = page.replace(source,replacement)
    return page.replace('/*DATA*/',json.dumps(report,ensure_ascii=False,separators=(',',':')).replace('<',r'\u003c'))


def build():
    report,stats = collect()
    target = view.private(WORK/'本轮顾问对照.html')
    target.write_text(render(report),encoding='utf8')
    view.private(WORK/'traces.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2),encoding='utf8')
    return target


if __name__=='__main__':
    print(build())
