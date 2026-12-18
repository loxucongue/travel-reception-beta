"""Reproject L's actual guest notes, without fabricating an M answer or rerunning a provider."""
from copy import deepcopy
import json

from beta.advisor_context import prepare_advisor_context
from scripts.advisor_coaching_coverage import by_turn, rows
from scripts.advisor_quality_cycle import read, require, write
from scripts.advisor_replay_matrix import code_fingerprint
from scripts.advisor_validation import runtime
from scripts.advisor_validation_ledger import WORK


def inspect(source, target):
    snapshot = read(target/'candidate.json')
    code = code_fingerprint(target, read(target/'manifest.json'))
    require(runtime() == code and read(source/'candidate.json') == snapshot, 'Wrong input for projection')
    report = dict(runtime=code, source_runtime=code_fingerprint(source, read(source/'manifest.json')),
                  config=snapshot['digest'], paid_calls=0, projections=0, notes=0, questioned=[], checks=[])
    for path in sorted((source/'D').glob('*-B-1.json')):
        tape = read(path)
        cid = tape['case']['source_conversation_id']
        records = rows(path.parent/'requests'/path.stem)
        by_turn(tape, snapshot, records)  # check source request hashes, turns and identity
        for rec in records:
            text = rec['body']['messages'][0]['content']
            context, _ = json.JSONDecoder().raw_decode(text.split('Runtime context (data,',1)[1].split('\n',1)[1])
            old = context['trip']
            # Exercise just the projection with real, pre-response state. No
            # future turns, simulated tools, inferred plan, or selected reply.
            state = {'trip':deepcopy(old)}
            prepared = prepare_advisor_context(snapshot, tape['case']['mode'], state)
            require(old == state['trip'], 'Source mutated')
            notes = prepared['trip'].get('concerns', {})
            for key, claim in old.get('concerns', {}).items():
                require('value' not in notes[key] and claim.get('evidence') == notes[key].get('evidence'),
                        'Unverified note or lost quote')
            report['projections'] += 1
            report['notes'] += len(notes)
            review = prepared.get('timing_scope', {}).get('connection_review')
            if review:
                report['questioned'].append([cid, rec['turn']])
            if cid == 1674 and rec['turn'] == 12:
                note = old['concerns']['permit_lead_time']
                require('1月13日' in note['value'] and '1月13日' not in str(notes), 'Old note not reproduced')
                pair, = review['pairs']
                require(pair['previous_arrival']['date']=='2027-01-06' and
                        pair['possible_departure']['date']=='2027-01-05', 'Lost chronology')
                report['checks'].append('old interpretation removed, conflicting legs visible, quotations retained')
    require(report['checks'] and report['projections']==read(source/'observed.json')['requests'],
            'Incomplete historical projection')
    return report


def sales_inputs(folder):
    """Fixed reviewer inputs, never predictions of user consent or model choices."""
    from types import SimpleNamespace
    from beta.advisor_context import conversation_focus
    from beta.advisor_delivery import visible_contracts
    from beta.catalog_runtime import system_text
    from scripts.advisor_validation_revision import fixtures, SALES
    snap = read(folder/'candidate.json')
    require(code_fingerprint(folder, read(folder/'manifest.json')) == runtime(), 'Runtime changed')
    cfg = snap['config']
    routes = {91008:'au-cn-p9', 91009:'au-cn-p11', 91010:'au-cn-p11',
              91011:'beijing-5d', 91012:'winter-harbin-9', 91013:'en-t5',
              91014:'au-cn-p11', 91015:'au-cn-p9', 91016:'au-cn-p11'}
    report = []
    for case in fixtures():
        cid = case['source_conversation_id']
        if cid not in SALES:
            continue
        mode = case['mode']
        prefix = []
        for i, sentence in enumerate(case['turns']):
            prefix.append(SimpleNamespace(id=str(i), payload={'role':'user', 'content':sentence}))
            pid = 'au-cn-p9' if (cid, i)==(91016,1) else routes[cid]
            ctx = dict(conversation_focus=conversation_focus(prefix), trip={'discussing_routes':[pid]},
                       business_time=case['turn_times'][i])
            system = system_text(snap, mode, ctx)
            body = system.split('Runtime context (data,',1)[1].splitlines()[1]
            parsed = json.loads(body)
            products = parsed.get('data',parsed)['current_product_evidence']['products']
            require([p['id'] for p in products]==[pid] and cfg['modes'][mode]['goal'] in system,
                    f'Inspect product/mode in {cid}/{i+1}')
            for state, signal in [('available', {}), ('prior_invitation', {'recorded_contact_invitations':[{}]}),
                                  ('blocked', {'_invitation_permission':'proactive_declined'})]:
                specs = visible_contracts(snap['tool_contracts'],cfg,mode,{**ctx,**signal})
                props = {s['function']['name']:s['function']['parameters']['properties'] for s in specs}
                expected = state=='available' and cfg['modes'][mode]['proactive_contact']
                for name in ('present','consult_guest'):
                    require(('invitation' in props[name]) == expected, 'Invitation scope drift')
                require('customer_message' not in props['present'] and
                        'quote_source_id' not in props['consult_guest'], 'Reply contract drift')
            report.append(dict(case=cid, mode=mode, turn=i+1, supplied_product=pid))
    require(set(SALES)=={r['case'] for r in report}, 'Missing sales fixtures')
    return dict(checks=report, runtime=runtime(), paid_calls=0,
                scope='Injected product and contact permission states. No actual model choices or customer replies.')


if __name__ == '__main__':
    base = WORK/'integrated'
    result = inspect(base/'l', base/'m2')
    write(base/'m2/context-diff.json', result)
    write(base/'m2/sales-inputs.json', sales_inputs(base/'m2'))
    print(result['projections'], result['notes'], result['checks'])
