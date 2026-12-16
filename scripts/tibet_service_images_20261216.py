"""Source-pinned vehicle and guest-room references for the Chinese Tibet rehearsal.

Use on a trial draft before recompiling. These are photographs from the named
route's introduction, never evidence of a booking, equipment, or room assignment.
The four image digests below were reviewed visually. No legacy text is imported.
"""
from hashlib import sha256
import json
from pathlib import Path

from beta.catalog import CatalogMaterial
from scripts.prepare_inherited_products_20261211 import PRODUCTS
from scripts.review_inherited_business_20261211 import EXPECTED_SHA, SOURCE


ROOT = Path(__file__).resolve().parents[1]
HTML = ROOT / 'private/business-html-20261206/中文 _ CITS中國國旅環球-China2Go.html'
HTML_SHA = 'f38969837b26f9a4bc44d261dad68d45c3c2d548be07f7de948057a7a96ace64'
EXTRACT_SHA = '5e233156e6cb8b621c209b2d7ebf649d2acc69b27cb9ca8d6c00a0ff97a3ce69'
SEATS = '847b006731d7f7506eae9a6a13ac7b4e6aa96af4af14145ca64529c6f33e9ec5'
ROOM = '550f0d06696a9b1289569d3b55f1943797c2d71ca3207f1334d7a61668b3a1bc'
LINZHI = '3155c76200a2148e6e62ec5731bdf8b730395998ac92eb921e623adc97e9b972'
WINTER = '77a897f4abf8c013e2ea1fcd9a22285e7d2eda6c623443733f41b6488122f7fa'
CAPTIONS = {
    SEATS: '拼团用车座椅和车内过道参考，具体车型以实际安排为准。',
    ROOM: '客房空间和休息区参考，实际酒店及房型以安排为准。',
    LINZHI: '客房和床头区域参考，实际房型及设备以安排为准。',
    WINTER: '冬季行程客房参考，图中为双床布局，实际房型以安排为准。',
}
# Product, duration and each group's first reviewed asset. Require a direct
# match in both the route's ordered group and the snapshot material registry.
REVIEWED = {
    'au-cn-a10': (10, 'tibet_overview_10d_vehicle', 'tibet_overview_10d_hotel_1', ROOM),
    'au-cn-b8': (8, 'tibet_essence_8d_vehicle', 'tibet_essence_8d_hotel_1', ROOM),
    'au-cn-l8': (8, 'tibet_linzhi_8d_vehicle', 'tibet_linzhi_8d_hotel', LINZHI),
    'au-cn-p11': (11, 'routes12-vehicle', 'routes12-hilton-room', ROOM),
    'au-cn-p9': (9, 'routes12-vehicle', 'routes12-hilton-room', ROOM),
    'au-cn-w8': (8, 'tibet_winter_8d_vehicle', 'tibet_winter_8d_hotel-a', WINTER),
}


def _checked(path, digest):
    data = path.read_bytes()
    if sha256(data).hexdigest() != digest:
        raise ValueError(f'Image review source mismatch: {path.name}')
    return data


def _blob(digest):
    target = ROOT / 'data/blobs' / digest
    if not target.exists():
        content = _checked(ROOT / 'private/material-blobs' / digest, digest)
        target.parent.mkdir(parents=True, exist_ok=True)
        try:
            with target.open('xb') as handle:
                handle.write(content)
        except FileExistsError:
            pass
    _checked(target, digest)


def service_images(snapshot):
    """Attach references in a trial draft, returning product -> vehicle/stay IDs."""
    if snapshot.get('trial_only') is not True:
        raise ValueError('A rehearsal draft is required')
    graph = snapshot['catalog']
    entities = {e['id']: e for e in graph['entities'] if e['id'] in REVIEWED and e['status'] == 'approved'}
    if not entities:
        return {}
    _checked(HTML, HTML_SHA)
    lines = _checked(HTML.with_name('4.txt'), EXTRACT_SHA).decode('utf8').splitlines()
    reuse = [dict(source_kind='business_document', source_id=HTML.name, sha256=HTML_SHA,
                  pointer=f'4.txt:L{first}-L{last}', quote='\n'.join(lines[first-1:last]))
             for first, last in ((90, 95), (119, 121))]
    runs = json.loads(_checked(ROOT / SOURCE, EXPECTED_SHA))['runs']
    original = json.loads(next(r['input_snapshot'] for r in runs if r['id'] == 15900))
    assets = {item['key']: (n, item) for n, item in enumerate(original['available_materials'])}
    links, sources, owners = {}, {}, {}
    for pid, (days, vehicle, stay, room_digest) in REVIEWED.items():
        e = entities.get(pid)
        if not e:
            continue
        if (e['kind'] != 'route' or e['supplier_id'] != 'china2go' or e['destination_ids'] != ['tibet']
                or e['duration_days']['value'] != days or e['duration_days']['state'] != 'known'
                or not any(x.get('sha256') == HTML_SHA for x in e['evidence'])):
            raise ValueError(f'Unreviewed product scope: {pid}')
        route_id = PRODUCTS[pid]
        route = original['skills']['routes'][route_id]
        for role, key, digest in (('vehicle', vehicle, SEATS), ('stay', stay, room_digest)):
            group = 'hotel' if role == 'stay' else 'vehicle'
            if pid != 'au-cn-w8':
                group += '_reference'
            index, asset = assets[key]
            if (group not in route['introduction_sequence'] or route['groups'][group]['assets'][0] != key
                    or route_id not in asset['routes'] or asset['content_group_key'] != group
                    or asset['media_hash'] != digest or asset['content_type'] != 'image'):
                raise ValueError(f'Unverified image binding: {pid} {role}')
            links.setdefault(pid, {})[role] = 'm-' + digest[:24]
            owners.setdefault(digest, []).append(pid)
            sources.setdefault(digest, []).extend(
                dict(source_id=Path(SOURCE).name, source_kind='legacy_release',
                     sha256=EXPECTED_SHA, pointer='run:15900/input_snapshot/' + ref)
                for ref in (f'skills/routes/{route_id}/groups/{group}/assets/0',
                            f'available_materials/{index}/media_hash'))

    additions = []
    for digest, pids in owners.items():
        review = dict(source_kind='operator_review', source_id='tibet-service-images-20261216',
                      pointer='visual-review/rehearsal-only/' + digest, sha256=digest)
        item = CatalogMaterial.model_validate(dict(
            id='m-' + digest[:24], sha256=digest, blob_path='data/blobs/' + digest, mime_type='image/jpeg',
            entity_ids=pids, caption=CAPTIONS[digest], status='approved',
            usage_permission=dict(state='known', value=True, evidence=[*reuse, review]),
            evidence=[*sources[digest], review],
        )).model_dump(mode='json')
        previous = [m for m in graph['materials'] if m['sha256'] == digest or m['id'] == item['id']]
        if previous and previous != [item]:
            raise ValueError('Existing material differs from reviewed scope: ' + item['id'])
        if not previous:
            additions.append(item)
    for digest in owners:
        _blob(digest)
    graph['materials'].extend(additions)
    for pid, items in links.items():
        ids = entities[pid]['material_ids']
        ids.extend(mid for mid in items.values() if mid not in ids)
    return links
