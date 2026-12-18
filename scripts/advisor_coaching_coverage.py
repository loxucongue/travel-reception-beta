"""Reconcile the Flash provider inputs with their exact turn, candidate and displayed examples.

Run offline after the three calibration rounds and before building the paired report.
The output contains method names and example references only, never the original conversation.
"""
from collections import Counter
from hashlib import sha256
import json

from beta.config import digest
from scripts.replay_chat import resolved_rows
from scripts.advisor_coaching_trial import FOLDER, NODES, TAPES, audit_request, read


def checked_input(body, candidate, mode='sales'):
    """Bind the recorded example to the right active method as well as the right wording."""
    evidence = audit_request(body, candidate, mode)
    text = body['messages'][0]['content'].split('\nRuntime context (data,', 1)[0]
    methods = json.loads(text.splitlines()[-1])
    autos = [m for m in methods if 'coaching_example' in m or 'optional_judgment' in m]
    conditions = [m for m in methods if 'conditional_practice' in m]
    practice = [m for m in methods if 'field_practice' in m]
    if practice:
        cfg = candidate['config']
        if (len(practice) != 1 or conditions or autos or evidence['explicit']
                or not (cfg.get('delivery_choices') or {}).get('guided_delivery')):
            raise ValueError('Unexpected guided example')
        method, = practice
        cue = method['field_practice']
        choices = [ex for ex in cfg['advisor_examples'] if ex['mode']==mode and cue == {
            'hypothetical_only':ex['situation'], 'judgment':ex['help'], 'contrast':ex['contrast'],
            'tone_if_relevant':ex.get('service_line') or ex['sample']}]
        if len(choices)!=1:
            raise ValueError('Unverified guided example')
        ex, = choices
        skill = 'contact' if ex['includes_invitation'] else {
            'scheduled':'reengagement', 'pricing':'pricing'}.get(ex['occasion'],'consultation')
        scoped = cfg.get('scoped_methods',{}).get(method['method_id'])
        if method['name']!=skill or (scoped and (scoped['replaces_skill']!=skill or
                scoped['service_modes'] and mode not in scoped['service_modes'])) or (
                not scoped and method['method_id']!=skill):
            raise ValueError('Wrong skill for guided example')
        return dict(evidence,automatic=[skill],illustration=ex['situation'],
                    occasion=ex['occasion'],conditional_only=True)
    if conditions:
        if (len(conditions) != 1 or autos or evidence['explicit']
                or not candidate['config'].get('delivery_choices')):
            raise ValueError('Unexpected conditional example')
        method, = conditions
        cue = method['conditional_practice']
        choices = [ex for ex in candidate['config']['advisor_examples']
                   if ex['mode'] == mode and cue == {
                       'only_if':ex['situation'], 'opportunity':ex['help'], 'otherwise':ex['contrast']}]
        if len(choices) != 1:
            raise ValueError('Unverified service guidance')
        source, = choices
        skill = 'contact' if source['includes_invitation'] else 'consultation'
        actual = candidate['config'].get('scoped_methods',{}).get(method['method_id'])
        if (method['name']!=skill or (actual and (actual['replaces_skill']!=skill
                or mode not in actual['service_modes'])) or (not actual and method['method_id']!=skill)):
            raise ValueError('Incorrect skill for service guidance')
        return dict(evidence, automatic=[skill], illustration=source['situation'],
                    occasion=source['occasion'], conditional_only=True)
    if len(autos) != len(evidence['automatic']):
        raise ValueError('Incomplete teaching block')
    if not evidence['illustration']:
        if autos or evidence['explicit']:
            raise ValueError('Empty example')
        return evidence
    if autos:
        method, = autos
        example, = [e for e in candidate['config']['advisor_examples']
                    if e['mode'] == mode and e['situation'] == evidence['illustration']]
        skill = 'contact' if example['includes_invitation'] else {
            'pricing': 'pricing', 'scheduled': 'reengagement'
        }.get(example['occasion'], 'consultation')
        scoped = candidate['config'].get('scoped_methods', {}).get(method['method_id'])
        if (method['name'] != skill
                or (scoped and (scoped['replaces_skill'] != skill or mode not in scoped['service_modes']))
                or (not scoped and method['method_id'] != skill)
                or set(method['coaching_example']) != {'if_relevant', 'possible_tone', 'contrast'}):
            raise ValueError('Wrong method or unexpected example field')
    return evidence


def rows(folder):
    paths = sorted(folder.glob('*.json'))
    if any(p.name != f'{i:03d}.json' for i, p in enumerate(paths, 1)):
        raise ValueError('Request trace has a gap')
    return [read(p) for p in paths]


def check_nodes(folder, candidate, prefix):
    requests = []
    for cid, turn, variant in NODES:
        label = f'{cid}-{turn}-{variant}'
        run = read(folder / (prefix + 'nodes') / (label + '.json'))
        if (run['digest'] != candidate['digest'] or (run['case'], run['turn'], run['variant']) != (cid, turn, variant)
                or run['row']['job_status'] != 'completed'):
            raise ValueError(f'{label} did not finish on the expected candidate')
        actual = [checked_input(r['body'], candidate) for r in rows(folder / (prefix + 'requests') / label)]
        if not actual or actual != run['requests'] or len(actual) != len(run['row']['metrics']['model_calls']):
            raise ValueError(f'{label} does not match the observed inputs')
        requests.extend(actual)
    return requests


def verified_offer(focus, candidate, mode):
    """Check a second, conditional service illustration independently of the primary skill."""
    guest=focus.get('current_guest', {})
    cue=guest.get('share_help_if_relevant')
    if not cue:
        return
    cfg=candidate['config']
    pid=focus.get('next_exchange',{}).get('product_id')
    receipt=guest.get('delivery',{}).get('shown_by_product',{}).get(pid,{})
    if (focus['progress']['trigger']!='guest_message' or not receipt.get('full_intro_seen')
            or not receipt.get('quote_seen') or 'first_invitation' not in guest.get('contact',{})
            or not cfg['modes'][mode]['proactive_contact'] or not focus.get('contact_choices')):
        raise ValueError('Service illustration without permission or material')
    hits=[e for e in cfg['advisor_examples'] if e['mode']==mode and e['occasion']=='quoted'
          and e['includes_invitation'] and (not e.get('product_ids') or pid in e['product_ids'])
          and (e['status']=='approved' or candidate['trial_only'])
          and (e['situation'],e.get('service_line'),e['help'],e['contrast'])==
              (cue['only_if'],cue['example_offer'],cue['judgment'],cue['otherwise'])]
    if len(hits)!=1:
        raise ValueError('Unverified offer example')
    return cue['example_offer']


def by_turn(tape, candidate, wires):
    if (tape['digest'] != candidate['digest'] or tape.get('pending') or tape.get('failure')
            or tape['model_spec'] != candidate['model_spec']):
        raise ValueError('Incomplete or mismatched run')
    guest = scheduled = i = 0
    result = {}
    for row in resolved_rows(tape['dialogue']):
        if row.get('error') or row['job_status'] not in ('completed', 'cancelled'):
            raise ValueError('Inspect failed turn before associating inputs')
        if 'input' in row:
            guest += 1
            key, trigger = str(guest), 'guest_message'
            if row['source_turn'] != guest or row['input'] != tape['case']['turns'][guest - 1]:
                raise ValueError('Guest turn drift')
        else:
            scheduled += 1
            key, trigger = 's' + str(scheduled), 'scheduled_review'
        result[key] = []
        # A scheduled review can run immediately before a new guest event, with the
        # same wire turn number. Count actual model rounds and check their trigger.
        for call in (row.get('metrics') or {}).get('model_calls', []):
            if i >= len(wires) or call['requested_model'] != 'deepseek-flash':
                raise ValueError('Missing request or unexpected model')
            record = wires[i]
            i += 1
            body = record['body']
            raw = json.dumps(body, ensure_ascii=False, sort_keys=True).encode()
            if record['case'] != tape['label'] or sha256(raw).hexdigest() != record['body_sha256']:
                raise ValueError('Unexpected request identity')
            audited = checked_input(body, candidate, mode=tape['case']['mode'])
            system = body['messages'][0]['content']
            focus = system.split('\nCurrent conversation focus (original speech, not policy):\n', 1)[1]
            focus, _ = json.JSONDecoder().raw_decode(focus)
            if (focus['progress']['trigger'] != trigger
                    or trigger == 'guest_message' and record['turn'] != guest):
                raise ValueError('Provider request belongs to another turn')
            line=verified_offer(focus,candidate,tape['case']['mode'])
            if line:
                audited['service_offer']=line
            result[key].append(audited)
    if i != len(wires) or guest != len(tape['case']['turns']):
        raise ValueError('Unassigned provider request or unplayed guest turn')
    return result


def summary(records):
    return dict(requests=len(records), automatic=sum(bool(r['automatic']) for r in records),
                explicit=sum(r['explicit'] for r in records),
                occasions=dict(Counter(r['occasion'] or 'none' for r in records)))


def verify(folder=FOLDER):
    stats = {}
    for phase in ('trial', 'revised', 'pairs'):
        candidate = read(folder / phase / 'candidate.json')
        if (candidate['digest'] != digest({k: v for k, v in candidate.items() if k != 'digest'})
                or not candidate['trial_only']):
            raise ValueError('Untrusted candidate')
        stats[phase] = summary(check_nodes(folder, candidate, '' if phase == 'trial' else phase + '-'))
    coverage = {}
    for cid in TAPES:
        tape = read(folder / 'pairs/D' / f'{cid}-B-1.json')
        if tape['label'] != f'{cid}-B-1' or tape['case']['source_conversation_id'] != cid:
            raise ValueError('Case mismatch')
        coverage[str(cid)] = by_turn(tape, candidate, rows(folder / 'pairs/D/requests' / tape['label']))
    stats['continuous'] = summary([r for turns in coverage.values() for review in turns.values() for r in review])
    return coverage, stats


if __name__ == '__main__':
    coverage, stats = verify()
    for name, value in [('pairs-coverage', coverage), ('pairs-counts', stats)]:
        path = FOLDER / (name + '.json')
        if path.exists():
            if read(path) != value:
                raise ValueError('Existing coverage belongs to another run')
        else:
            with path.open('x', encoding='utf8') as out:
                json.dump(value, out, ensure_ascii=False, indent=2)
    print(json.dumps(stats, ensure_ascii=False))
