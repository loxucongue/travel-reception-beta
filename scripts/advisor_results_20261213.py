"""Summarize recorded executions. Never use wording matches as quality grades."""
from collections import Counter
from math import ceil
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'private/advisor-flash-20261213'


def read(path):
    return json.loads(path.read_text('utf8'))


def quantiles(xs):
    values = sorted(x for x in xs if isinstance(x, (int, float)))
    return {f'p{p}': round(values[ceil(len(values)*p/100)-1], 2) if values else None for p in (50,95)}


def route_id_pattern(catalog):
    '''Detect internal compound lookup keys in output, excluding public names.'''
    keys = []
    for entity in catalog['entities']:
        key = entity['id']
        if entity['kind'] != 'route' or not any(c in key for c in '-_'):
            continue
        if not any(key.casefold() in name.casefold() for name in entity['names'].values()):
            keys.append(re.escape(key))
    if keys:
        return re.compile(r'(?<![a-z0-9_-])(?:' + '|'.join(keys) + r')(?![a-z0-9_-])', re.I)


def audit(r, manifest, route_ids=None):
    case = r['case']
    turns = r['dialogue']
    foreground = [t for t in turns if 'input' in t]
    faults = []
    if (r.get('digest') != manifest['digest'] or r.get('model_spec') != manifest['model_spec']
            or case not in manifest['cases'] or manifest['model_spec']['model'] != 'deepseek-flash'):
        faults.append('version_or_scope')
    if (r.get('failure') or r.get('pending') or not r.get('customer_tape_complete')
            or 'tail' not in r or [t['input'] for t in foreground] != case['turns']
            or [t.get('business_time') for t in foreground] != case['turn_times']):
        faults.append('incomplete')
    stop = False
    tools, invitations, packages = Counter(), [], []
    for num, t in enumerate(turns, 1):
        m = t.get('metrics', {})
        if t.get('job_status') not in ('completed','cancelled') or t.get('error') or m.get('sent'):
            faults.append(f'check_execution_{num}')
        if any(c.get('returned_model') not in (None,'deepseek-flash') for c in m.get('model_calls', [])):
            faults.append('model_changed')
        visible=[t.get('output') or '']
        for tool in t.get('tool_evidence',[]):
            result=tool['result']
            if tool['name']=='present' and result.get('presentation_id'):
                visible.extend(c.get('reason') or '' for c in result.get('cards',[]))
        markers=('[Prior wording only · claims unverified]','[Assistant reply]','[Advisor reply]','[event_id=')
        if any(marker in message for marker in markers for message in visible):
            faults.append(f'history_marker_review_{num}')
        if route_ids and any(route_ids.search(message) for message in visible):
            faults.append(f'route_id_review_{num}')
        if stop and 'input' not in t and (any(visible) or any(
                tool['name']=='present' and tool['result'].get('presentation_id')
                and not tool['result'].get('already_presented') for tool in t.get('tool_evidence',[]))):
            faults.append(f'proactive_after_stop_{num}')
        permission = t.get('communication',{}).get('proactive_permission',{})
        if permission.get('state') == 'known':
            stop = permission.get('value') == 'declined'
        if t.get('terminal_action') == 'contact_invitation':
            invitations.append(num)
        for e in t.get('tool_evidence', []):
            result = e['result']
            tools[result.get('status','unknown')] += 1
            if e['name'] == 'present' and result.get('kind') == 'introduction' and result.get('presentation_id'):
                packages.append(dict(turn=num, route=result['product_id'], count=len(result['items']),
                                     complete=result.get('complete',False)))
    return dict(case=case['source_conversation_id'], repeat=r['repeat'], origin=case['origin'],
                held_out=case.get('held_out'), turns=len(foreground), background=len(turns)-len(foreground),
                tools=dict(tools), packages=packages, invitation_actions=invitations, faults=faults,
                calls=sum(len(t.get('metrics',{}).get('model_calls',[])) for t in turns),
                check_timing=r.get('timing_audit',{}).get('review_required'), label=r['label'])


def collect(folder):
    manifest = read(folder/'manifest.json')
    logs = [read(p) for p in sorted(folder.glob('*-B-*.json'))]
    route_ids = route_id_pattern(read(folder/'catalog.json'))
    records = [audit(r,manifest,route_ids) for r in logs]
    measures = [t['metrics'] for r in logs for t in r['dialogue'] if 'input' in t and t.get('job_status')=='completed']
    return dict(digest=manifest['digest'], records=records, calls=sum(v['calls'] for v in records),
                first=quantiles(m.get('first_effective_seconds') for m in measures),
                total=quantiles(m.get('total_seconds') for m in measures),
                pending_technical_review=[v['label'] for v in records if v['faults']],
                scope='Recorded technical evidence only. Repeats do not increase unique scenario count.')


if __name__ == '__main__':
    for folder in sorted(BASE.glob('*/*/D')):
        if not (folder/'manifest.json').is_file():
            continue
        result = collect(folder)
        (folder.parent/'technical-review.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
        print(folder.parent.relative_to(BASE), len(result.pop('records')), result)
