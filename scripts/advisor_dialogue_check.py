"""Inspect new requests while executing old actions, offline. No text scoring."""
import argparse
import asyncio
from hashlib import sha256
import json

from scripts.advisor_dialogue_candidate import PIN, SOURCE, build, save
from scripts.advisor_expression_review import prepare
from scripts.tibet_advisor_20261216 import freeze_candidate
from scripts.tibet_trace_check_20261216 import read, replay, Recorded


def paths():
    return [SOURCE.parent / group / 'D' / f'{cid}-B-{attempt}.json' for group, cid, attempt in (
        ('reconnect', 870, 3), ('retest', 1468, 2), ('reconnect', 1594, 3),
        ('retest', 1658, 2), ('retest', 1979, 2))]


class Observe(Recorded):
    async def stream(self, system, messages, *args, **kwargs):
        async for event in super().stream(system, messages, *args, **kwargs):
            yield event
        methods = json.loads(system.split('\nRuntime context (data,')[0].splitlines()[-1])
        selected = [method['name'] for method in methods]
        head = system.split('\nActive configured methods')[0]
        example = json.loads(head.splitlines()[-1]) if '\nIllustrative contrast only.' in head else None
        data = json.loads(system.split('\nRuntime context (data,')[1].splitlines()[1])
        data = data.get('data', data)
        products = data.get('current_product_evidence', {}).get('products', [])
        light = [p['id'] for p in products if 'introductions' in p.get('not_loaded', [])]
        actions = data.get('current_turn_actions', [])
        intro_read = any(a.get('arguments', {}).get('name') == 'introduction' for a in actions)
        if light and (('introduction' in selected and not intro_read)
                      or any(a['tool'] != 'load_skill' for a in actions)):
            raise ValueError('Unexpected view for a previously shown product')
        if any('亲友讨论时直接给' in method['instructions'] for method in methods):
            raise ValueError('Predecessor skill still active')
        self.inputs[-1].update(chars=len(system), methods=selected, focused=light,
                               judgment=[m['name'] for m in methods if m.get('optional_judgment')],
                               illustration=example['situation'] if example else None)


async def inspect(path, snapshot):
    tape = read(path)
    if (tape['digest'] != PIN or not tape.get('customer_tape_complete')
            or tape['case']['held_out'] or tape['model_spec'] != snapshot['model_spec']):
        raise ValueError('Unverified baseline')
    result = await replay(path, tape, snapshot, recorder=Observe)
    originals = sorted((path.parent / 'requests' / path.stem).glob('*.json'))
    requests = [i for r in result['rows'] for i in r.get('requests', [])]
    for i, (frame, previous) in enumerate(zip(requests, originals, strict=True), 1):
        frame['previous_chars'] = len(read(previous)['body']['messages'][0]['content'])
        frame['previous_sha256'] = sha256(previous.read_bytes()).hexdigest()
        frame['index'] = i
    if any(row.get('changes') for row in result['rows']):
        raise ValueError('Review differing tool results')
    return result


async def skill_probes(snapshot, manifest, work):
    """In separate copies, force a *read* at missed opportunities, then stop.

    There is no customer-facing assertion about which action the model would
    take, and no synthetic answer is kept in the evidence or the source tape.
    """
    report = {'scope':'Injected reads only. No model decision or reply.',
              'release':snapshot['digest'], 'tests':[]}
    for path in paths():
        tape = read(path)
        cid = tape['case']['source_conversation_id']
        turn = {870:5, 1468:4, 1979:6}.get(cid)
        if not turn:
            continue
        if tape['digest'] != PIN or tape['model_spec'] != snapshot['model_spec']:
            raise ValueError('Unexpected source')
        i = next(i for i,r in enumerate(tape['dialogue']) if r.get('source_turn') == turn)
        tape['dialogue'] = tape['dialogue'][:i+1]
        row = tape['dialogue'][-1]
        row['tool_evidence'] = [{'name':'load_skill', 'arguments':{'name':'contact'},
                                 'result':{'status':'success'}, 'record_id':row['job_id']+':0:0'}]
        row.update(output='[End of isolated probe]', terminal_action=None)
        result = await replay(path, tape, snapshot, recorder=Observe)
        initial, loaded = result['rows'][-1]['requests']
        if (initial['illustration'] or not loaded['illustration'] or initial['judgment'] != ['contact']
                or any(r.get('changes') for r in result['rows'])):
            raise ValueError('Review availability of contact example')
        item = dict(case=cid, turn=turn, source_sha256=manifest['会话'][path.stem]['sha256'],
                    auto=initial['judgment'], explicit=loaded['illustration'])
        report['tests'].append(item)
        print(cid, turn, loaded['illustration'], flush=True)
    if len(report['tests']) != 3:
        raise ValueError('Incomplete development probes')
    freeze_candidate(work / 'skill-probes.json', report)


async def main(probes=False):
    snap = build()
    work = save(snap)
    manifest = prepare(paths())
    if manifest['候选'] != PIN:
        raise ValueError('Review input version')
    if probes:
        return await skill_probes(snap, manifest, work)
    report = {'release':snap['digest'], 'baseline':PIN, 'tapes':[],
              'scope':'Recorded actions. No new model replies or quality grades.'}
    for path in paths():
        result = await inspect(path, snap)
        result['sha256'] = manifest['会话'][path.stem]['sha256']
        report['tapes'].append(result)
        print(result['id'], [(r['turn'], i['previous_chars'], i['chars'], i['illustration'])
              for r in result['rows'] if r.get('turn') for i in r['requests'][:1]], flush=True)
    rows = [row for t in report['tapes'] for row in t['rows'] if 'requests' in row]
    frames = [frame for r in rows for frame in r['requests']]
    report['stats'] = dict(inbound=sum(bool(r['turn']) for r in rows),
        timers=sum(not r['turn'] for r in rows), tools=sum(r['tools'] for r in rows),
        requests=len(frames), lighter_view=sum(bool(f['focused']) for f in frames),
        judgments=sum(bool(f['judgment']) for f in frames),
        examples=sum(bool(f['illustration']) for f in frames),
        all_before=sum(f['previous_chars'] for f in frames), all_after=sum(f['chars'] for f in frames))
    print(report['stats'])
    target = work / 'traces.json'
    if not target.exists():
        with target.open('x', encoding='utf8') as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
    elif read(target) != report:
        raise ValueError('Report changed, inspect differences before saving')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probes', action='store_true', help=skill_probes.__doc__)
    asyncio.run(main(parser.parse_args().probes))
