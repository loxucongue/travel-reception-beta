"""Reproducible, local-only scope and evidence checks. Never grade dialogue by matching words."""
from collections import Counter
from hashlib import sha256
import json

from scripts.winter_report_20261213 import WORK, pct, read, write

ZH = [1674,870,1535,910010,910003,910000,910002,910004,910005,910007,900000,900001,900004,900005,900006,900008,900010,900012,900014,900018]
EN = [910011,910001,910006,910009,910013,900020,900021,900022,900023,900024,900025,900026,900027,900028,900029,900030,900031,900032,900034,900035]
RISKS = [910003,910010,910011,900005,900010,900028]


def scope(folder):
    path = folder / 'manifest.json'
    manifest = read(path)
    cases = {c['source_conversation_id']: c for c in manifest['cases']}
    if len(ZH) != 20 or len(EN) != 20 or len(set(ZH + EN)) != 40:
        raise ValueError('Scope must have 40 distinct cases')
    for lang, ids in [('zh', ZH), ('en', EN)]:
        if any(cases[i].get('language', 'zh') != lang for i in ids):
            raise ValueError('Check language mix')
    if sum(len(cases[i]['turns']) > 1 for i in ZH + EN) < 12:
        raise ValueError('Missing multi-turn coverage')
    return {'frozen': manifest['digest'], 'manifest': sha256(path.read_bytes()).hexdigest(),
            'zh': ZH, 'en': EN, 'repeat_risks': RISKS,
            'gate': '40 unique cases, first completed run per case, 36 acceptable, no critical issue including repeats; retain interruptions. Developer assessment only.'}


def summarize(folder):
    plan = read(folder / 'scope.json')
    if plan != scope(folder):
        raise ValueError('Scope drift')
    manifest = read(folder / 'manifest.json')
    cases = {row['source_conversation_id']: row for row in manifest['cases']}
    reviews = read(folder / 'assessment.json') if (folder / 'assessment.json').exists() else {}
    first, total, rows, missing = [], [], [], []
    primary = {}
    products = Counter()
    intros = Counter()
    routes={e['id'] for e in read(folder/'D'/'catalog.json')['entities'] if e['kind']=='route' and e['status']=='approved'}
    for i in ZH + EN:
        complete = 0
        for f in sorted((folder / 'D').glob(f'{i}-B-*.json')):
            log = read(f)
            if (log['digest'] != plan['frozen'] or log['model_spec'] != manifest['model_spec']
                    or log['case']['source_conversation_id'] != i
                    or f.stem != f"{i}-B-{log['repeat']}"):
                raise ValueError('Case, version or provider mismatch')
            turns = log['dialogue']
            inputs = [t['input'] for t in turns if t.get('input')]
            if inputs != cases[i]['turns'][:len(inputs)]:
                raise ValueError(f'Unexpected customer input in {f.name}')
            done = bool(log.get('customer_tape_complete') and log.get('tail')
                        and inputs == cases[i]['turns'] and not log.get('failure'))
            grade = reviews.get(f.stem, '未评定').split(' · ')[0] if done else '未完成'
            basis = done and i not in primary
            if done:
                primary.setdefault(i, grade)
                complete += 1
            tools = Counter()
            seen, shown = set(), set()
            for t in turns:
                m = t.get('metrics') or {}
                if t.get('input'):
                    for key, samples in [('first_effective_seconds', first), ('total_seconds', total)]:
                        if m.get(key) is not None:
                            samples.append(m[key])
                for call in t.get('tool_evidence', []):
                    result = call['result']
                    if call['name']=='read_catalog' and result.get('status')=='success':
                        seen.update(item['id'] for item in result.get('items',[]) if item.get('id') in routes)
                    if (call['name']=='present' and result.get('kind')=='introduction'
                            and result.get('complete') and result.get('product_id') in routes
                            and result.get('status')=='success' and not result.get('already_presented')):
                        shown.add(result['product_id'])
                    if (result.get('status') == 'success' and not result.get('already_presented')
                            and call['name'] == 'present'):
                        tools[result.get('kind') or 'other'] += 1
            last = turns[-1] if turns else {}
            invited = last.get('invitation_history', {}).get('recorded_contact_invitations', [])
            if basis:
                products.update(seen)
                intros.update(shown)
            rows.append(dict(run=f.stem, language='zh' if i in ZH else 'en', done=done, review=grade,
                             basis=basis, seen=sorted(seen), shown=sorted(shown),
                             waiting_for_human=sum(t['terminal_action']=='awaiting_human' for t in turns),
                             status_counts=dict(Counter(t['job_status'] for t in turns)),
                             customer_tape='history' if i<900000 else 'designed',
                             inbound=len(inputs), background=len(turns)-len(inputs),
                             invitations=len(invited), presentations=dict(tools),
                             terminal=last.get('terminal_action'), outside_window=(log.get('tail') or {}).get('outside_window')))
        needed = 3 if i in RISKS else 1
        if complete < needed:
            missing.append({'id':i, 'additional_runs':needed-complete})
    acceptable = sum(g in ('可用','可润色') for g in primary.values())
    critical = [r['run'] for r in rows if r['review']=='不可接受']
    pending = [r['run'] for r in rows if r['done'] and r['review'] not in ('不可接受','可用','可润色','需改进')]
    return dict(digest=plan['frozen'], unique_completed=len(primary), acceptable=acceptable,
                primary_reviews=dict(Counter(primary.values())), critical=critical, pending=pending, missing=missing,
                product_reads=dict(products), introductions=dict(intros),
                not_directly_read=sorted(routes-products.keys()),
                not_presented=sorted(routes-intros.keys()),
                first_seconds=[pct(first,.5),pct(first,.95)], total_seconds=[pct(total,.5),pct(total,.95)],
                eligible_for_further_review=bool(acceptable>=36 and not (missing or pending or critical)
                    and not any(r['outside_window'] for r in rows)), runs=rows)


if __name__ == '__main__':
    folder = WORK / 'continuation' / 'consult'
    result = summarize(folder)
    write(folder / 'acceptance.json',result)
    print(json.dumps({k:v for k,v in result.items() if k!='runs'},ensure_ascii=False))
