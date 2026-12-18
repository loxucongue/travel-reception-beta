"""Offline 1.0 transcript audit. No extraction, network, PII export or answer scoring."""
import hashlib
import json
import re
import zipfile
from collections import Counter, defaultdict
from pathlib import Path


def load_archive(path):
    groups = defaultdict(list)
    with zipfile.ZipFile(path) as archive:
        sources = [i for i in archive.infolist() if i.filename == '原始记录.jsonl']
        if len(sources) != 1 or sources[0].file_size > 256 * 1024**2:
            raise ValueError('Missing, duplicate or oversized JSONL')
        with archive.open(sources[0]) as stream:
            for raw in stream:  # U+2028 is legal inside a JSON string.
                if not raw.strip():
                    continue
                row = json.loads(raw.decode('utf-8-sig'))
                groups[row['conversation_id']].append(row)
    return groups


def public_ai(row):
    return row['role'] == 'AI' and not row['private'] and row['status'] in ('read','delivered','sent')


def guest(row):
    return row['role'] == '客户' and not row['private']


def audit(groups):
    stats = Counter(conversations=len(groups))
    inboxes = set()
    for rows in groups.values():
        rooms = False
        for i, row in enumerate(rows):
            stats['events'] += 1
            inboxes.add(row['inbox'])
            text = row.get('content') or ''
            ai = public_ai(row)
            stats['ai_public_nonfailed'] += ai
            stats['guest'] += guest(row)
            if ai or guest(row):
                stats['explicit_stay_hits'] += bool(re.search(
                    r'連住|连住|連續住|连续住|連著住|连着住|拉[薩萨].{0,7}[三3][夜晚]|第\s*[三3]\s*[夜晚]|前[後后].{0,10}日喀[則则]',text))
            if ai and '這是絨布旅館的住宿環境' in text:
                stats['room_caption'] += 1
                rooms = True
                if i >= 2 and all(public_ai(x) and x.get('files')=='image' for x in rows[i-2:i]):
                    stats['two_images_before_caption'] += 1
            if guest(row) and re.fullmatch(r'朋友[\s。！～~!]*',text):
                stats['friend'] += 1
                if i+1 < len(rows) and public_ai(rows[i+1]):
                    stats['friend_immediate_ai'] += 1
                    reply = rows[i+1].get('content') or ''
                    stats['friend_age_check'] += '同行的朋友中是否有65歲以上長輩或是孩童' in reply
        stats['room_conversations'] += rooms
    return dict(stats,inboxes=len(inboxes))


def check_tape(rows, case):
    """Require ordered messages and exact group-end timestamps, no fuzzy matching."""
    incoming = [r for r in rows if guest(r)]
    pieces = []
    index = 0
    for turn, end in zip(case['turns'],case['turn_times'],strict=True):
        while index < len(incoming):
            event = incoming[index]
            index += 1
            if event.get('files') or not event.get('content'):
                return False
            pieces.append(event['content'])
            if event['created_at'] == end:
                break
        else:
            return False
        if '\n'.join(pieces) != turn:
            return False
        pieces = []
    return index == len(incoming)


def check_node(rows, node, stop):
    prior = [(r['created_at'],'user' if guest(r) else 'assistant',r['content'])
             for r in rows[:stop] if (guest(r) or public_ai(r)) and r.get('content')]
    observed = [(x['occurred_at'],x['role'],x['content']) for x in node['prior']]
    return (prior == observed and guest(rows[stop]) and rows[stop]['created_at']==node['clock']
            and rows[stop]['content']==node['input'])


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive',type=Path)
    parser.add_argument('manifest',type=Path)
    args = parser.parse_args()
    groups = load_archive(args.archive)
    results = audit(groups)
    results['sha256'] = hashlib.sha256(args.archive.read_bytes()).hexdigest()
    results['exact_guest_tapes'] = {c['source_conversation_id']:check_tape(
        groups.get(c['source_conversation_id'],[]),c)
        for c in json.loads(args.manifest.read_text('utf-8'))['cases'] if c.get('group')=='calibration'}
    print(json.dumps(results,indent=2))
