"""Review and compose the ordered rehearsal material without fabricating assets."""
from hashlib import sha256
from pathlib import Path
from scripts.tibet_service_images_20261216 import service_images

# Hero choice is editorial data. Other scenes remain linked for questions or later follow-up.
HERO = {'au-cn-p9':2,'au-cn-p11':2,'au-cn-l8':2,'au-cn-a10':4,'au-cn-b8':4,'au-cn-w8':3}
PRIVATE = {'en-t5','en-t6','en-a8','en-b8','en-c9','en-d9','en-e10','en-f11','en-g13'}
SEASONAL = {'en-p11','en-p9','en-w8'}


def localized(zh, hans, en):
    return {'zh':zh, 'en':en, 'by_mode':{'au_chinese':{'zh':hans}}}


def arrange_introductions(snapshot):
    photos = service_images(snapshot)
    if set(photos)!=set(HERO):
        raise ValueError('Check product-specific vehicle and room evidence')
    graph = snapshot['catalog']
    entities = {e['id']:e for e in graph['entities'] if e['status']=='approved'}
    mats = {m['id']:m for m in graph['materials'] if m['status']=='approved'}
    proof = dict(source_kind='operator_review',source_id=Path(__file__).name,
                 sha256=sha256(Path(__file__).read_bytes()).hexdigest())
    seen = set()
    for pack in graph['introductions']:
        pid = pack['product_id']
        if pack['status']!='approved' or pid not in HERO.keys() | PRIVATE | SEASONAL:
            continue
        if pid in seen or entities[pid]['destination_ids']!=['tibet']:
            raise ValueError('Review package scope')
        seen.add(pid)
        sources = [dict(proof, pointer=pid)]
        facts = {f['id']:f for f in entities[pid]['facts'] if
                 f['status']=='approved' and f['audience']=='customer'}
        items = pack['items']
        service = facts[pid+'-advisor-service']
        if pid in HERO:
            refs = {i['reference_id']: i for i in items if i['kind']=='fact'}
            images = [i for i in items if i['kind']=='material']
            if len(images)!=4 or images[0].get('image_role')!='overview' or len(refs)!=6:
                raise ValueError('Review changed opening sequence')
            def photo(role):
                mid = photos[pid][role]
                if pid not in mats[mid]['entity_ids']:
                    raise ValueError('Missing service association')
                sources.extend(mats[mid]['evidence'])
                return dict(id=pid+'-show-'+role,kind='material',reference_id=mid,image_role=role)
            def copy(n):
                return refs[f'{pid}-opening-{n}']
            # Keep every scenic text, one characteristic photo plus the map.
            # A single photo should sit by its own paragraph, never illustrate a different stop.
            parts = [images[0],copy(1)]
            for n in range(2,5):
                if n==HERO[pid]:
                    parts.append(images[n-1])
                parts.append(copy(n))
            pack['items'] = [*parts,photo('stay'),refs[pid+'-advisor-stay'],
                             photo('vehicle'),refs[service['id']]]
            included, = [f for f in facts.values() if f['key']=='included']
            sources.extend(included['evidence'])
            stay = facts[pid+'-advisor-stay']
            for lang, appendix in [('zh','照片是客房示意，房型按實際安排喔。'),
                                   ('en','The photo illustrates a room, not a confirmed room type.')]:
                stay['value'][lang] += ' '+appendix
            stay['value']['by_mode']['au_chinese']['zh'] += ' 照片是客房示意，房型以实际安排为准。'
            stay['evidence'].extend([*mats[photos[pid]['stay']]['evidence'],sources[0]])
            service['value']=localized(
                '這是車內座位的參考照，實際車型要看當團安排。沿途有司機和導遊，會找合適的地方停下來休息。這團不排購物站，時間就留給沿途風景～',
                '这是车内座位的参考照，实际车型要看当团安排。沿途有司机和导游，会找合适的地方停车休息。行程不安排购物站，时间就留给沿途的风景。',
                'Here’s a reference photo of the seating. The vehicle may vary. You’ll have a driver and a guide, with breaks at suitable stops along the way. There are no shopping stops.')
        else:
            # A private tour is a different service. Lead with the scope of
            # the private party, then finish on the distinctive scenery.
            if items[-1]['reference_id']!=service['id'] or items[1]['kind']!='fact':
                raise ValueError('Review English introduction order')
            pack['items']=[*items[:2],items[-1],*items[2:-1]]
        service['evidence'].extend(sources)
        pack['evidence'].extend(sources)
        pack['version']='advisor-20261216-'+proof['sha256'][:12]
    if seen != HERO.keys() | PRIVATE | SEASONAL:
        raise ValueError('Incomplete Tibet intro review')
