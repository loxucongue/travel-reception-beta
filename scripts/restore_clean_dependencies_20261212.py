"""Explicit source-reviewed migration for rehearsal; no DB/default-release mutation."""
from copy import deepcopy
from pathlib import Path
import hashlib
import json
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.catalog import Catalog
from scripts.prepare_inherited_products_20261211 import PRODUCTS
from scripts.review_inherited_business_20261211 import EXPECTED_SHA, SOURCE

OUT = ROOT / 'private/clean-dependencies-20261212-v3'
BASE = ROOT / 'private/advisor-integrated-candidate-20261211/catalog.json'
MAPS = dict(zip(PRODUCTS, ['m-cf2574ba202e12b45fdce026', 'm-b92935d4c49382c0ee048ff6',
    'm-b29c9851e94ba722657cf3e7', 'm-5e37eaed6313f6f33d91902c',
    'm-9f2b9ade01e5c55366037032', 'm-8869e89dd55a405277473d3b']))


def restore(graph, snapshot, sha, blob_root):
    if sha != EXPECTED_SHA:
        raise ValueError('Source has not been reviewed')
    result = deepcopy(graph)
    entities = {e['id']: e for e in result['entities']}
    audit = []
    for product, legacy in PRODUCTS.items():
        entity = entities[product]
        route = snapshot['skills']['routes'][legacy]
        facts = {f['id'].rsplit('.', 1)[-1]: (i, f) for i, f in enumerate(route['facts'])}
        used = {}

        def proof(suffix, quote=None):
            index, original = facts[suffix]
            quote = original['text'] if quote is None else quote
            if not quote or quote not in original['text']:
                raise ValueError('Reviewed excerpt absent: ' + original['id'])
            used.setdefault(suffix, []).append(quote)
            return {'source_id': 'production-runs-private.json', 'sha256': sha,
                'pointer': f'run:15900/input_snapshot/skills/routes/{legacy}/facts/{index}',
                'quote': quote, 'source_kind': 'business_document'}

        def add(key, value, evidence):
            fact = {'id': product + '-clean-' + key, 'key': key, 'value': value,
                'scope': {'product_ids': [product]}, 'evidence': evidence,
                'audience': 'customer', 'status': 'approved',
                'qualifier_fact_ids': [product + '-market-scope']}
            entity['facts'].append(fact)
            return fact['id']

        group = add('group_terms',
            '本中文導遊拼團滿2人發團、最多6人，1位也可以報名拼團；實際成團及名額另行確認。'
            '4位及以上可以洽詢獨立成團及自選日期，具體日期與安排需另外核對。',
            [proof('departure_group_policy', q) for q in (
                '普通拼團升級為滿2人發團、6人滿團',
                '1位可報名拼團，不是1位即可發團，也不是2位獨享整台車。',
                '4位及以上可獨立成團自選日期的既有條件不變')])
        pace = add('travel_pace',
            '沿途會在合適地點安排休息及洗手間，車程依實際路段和路況。'
            '拼團的路線及景點停留按團體安排；若希望調整停留或住宿，可以按獨團條件另行討論。',
            [proof('long_drive_rest')])
        if product in ('au-cn-p11', 'au-cn-p9'):
            include_quote = facts['price'][1]['text'].split('包含：', 1)[1].split('\n', 1)[0]
            exclusion_quote = facts['price'][1]['text'].split('不含：', 1)[1].split('\n', 1)[0]
            inclusion_proof = [proof('price', '包含：' + include_quote)]
            exclusion_proof = [proof('price', '不含：' + exclusion_quote)]
        else:
            # Keep only the source inclusion sentence; later gift/insurance detail
            # is deliberately outside this approval, never returned as evidence.
            raw = facts['included'][1]['text']
            include_quote = raw.split('；', 1)[0].split('。', 1)[0]
            if '50萬' in include_quote:
                include_quote = include_quote.split('旅行社責任險', 1)[0].split('責任險', 1)[0].rstrip('、/及')
            if '不含' in include_quote:
                include_quote = include_quote.split('不含', 1)[0].rstrip('；，')
            inclusion_proof = [proof('included', include_quote)]
            if 'excluded' in facts:
                exclusion_quote = facts['excluded'][1]['text'].split('。', 1)[0]
                exclusion_proof = [proof('excluded', exclusion_quote)]
            else:
                exclusion_quote = '不含機票、午晚餐、小費'
                exclusion_proof = [proof('included', exclusion_quote)]
        inclusion = add('included', include_quote, inclusion_proof)
        exclusion = add('excluded', exclusion_quote, exclusion_proof)
        # Explain no-shopping, without importing compensation numbers or a
        # sweeping claim that every expense is included.
        trust = add('shopping',
            '純玩，不安排購物店，無購物約定寫入合同。費用包含範圍另見本產品說明，賠償條件以實際有效合同為準。',
            [proof('followup_20261019_trust', q) for q in ('不安排氧氣店、高反「醫生」打針、藏藥、天珠唐卡等購物點。', '承諾會白紙黑字寫進正規旅遊合同裡')]
            if 'followup_20261019_trust' in facts else
            [proof('shopping', '純玩無購物，無購物約定寫入合約')])
        if product in ('au-cn-p11', 'au-cn-p9'):
            add('gift', facts['followup_20261019_tea'][1]['text'], [proof('followup_20261019_tea')])
        if product == 'au-cn-a10':
            add('group_six_people', '六位一起报名按独立成团安排，不拼其他旅客；日期与报价另按适用条件核对。',
                [proof('group', '本線6位一起報名按獨立成團安排、不拼其他旅客，可另選出發日期')])
        for suffix in ('potala_culture', 'barkhor_culture'):
            if suffix in facts:
                add(suffix, facts[suffix][1]['text'], [proof(suffix)])

        # A concise approved introduction, not a claim that the 60 old groups
        # and old images have all been restored. Current poster remains primary.
        mid = MAPS[product]
        material = next(m for m in result['materials'] if m['id'] == mid)
        if material['status'] != 'approved' or material['usage_permission']['value'] is not True:
            raise ValueError('Current poster not approved')
        path = blob_root / material['sha256']
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != material['sha256']:
            raise ValueError('Poster bytes missing or changed')
        outline = next(f for f in entity['facts'] if f['key'] == 'route_outline' and f['status'] == 'approved')
        items = [('material', mid), ('fact', outline['id']), ('fact', group),
                 ('fact', inclusion), ('fact', exclusion), ('fact', pace), ('fact', trust)]
        result['introductions'].append({'id': product + '-clean-intro', 'product_id': product,
            'version': 'reviewed-dependencies-20261212', 'status': 'approved',
            'service_modes': ['sales'], 'evidence': outline['evidence'],
            'items': [{'id': product + '-clean-intro-' + str(i), 'kind': kind, 'reference_id': ref}
                      for i, (kind, ref) in enumerate(items)]})
        # Remove the stale assertion that none of the inherited facts exist.
        scope = next(f for f in entity['facts'] if f['id'] == product + '-market-scope')
        scope['value']['unresolved_base_material'] = '已恢复本产品经审查的团型、包含/不含及简明介绍；旧报价、未核实住宿/设备和旧宣传未恢复，未知条件仍须核对。'
        for suffix, (_, fact) in facts.items():
            audit.append({'product': product, 'legacy_fact_id': fact['id'],
                'disposition': 'selected_scoped_excerpt' if suffix in used else 'not_restored',
                'restored_quotes': used.get(suffix, []), 'original_source_ref': fact.get('source_ref'),
                'reason': '新版已有内容优先；价格、身份政策、住宿/设备、旧赠送及宣传未在本次批准范围。' if suffix not in used else '仅引用经过逐项审核的片段，其余原文保留在私有审查记录。'})
    checked = Catalog.model_validate(result).model_dump(mode='json')
    for key in ('prices', 'financial_terms', 'materials', 'rules'):
        assert checked[key] == Catalog.model_validate(graph).model_dump(mode='json')[key]
    return checked, audit


def main():
    raw = (ROOT / SOURCE).read_bytes()
    sha = hashlib.sha256(raw).hexdigest()
    snapshot = json.loads(next(r for r in json.loads(raw)['runs'] if r['id'] == 15900)['input_snapshot'])
    graph, audit = restore(json.loads(BASE.read_text('utf8')), snapshot, sha, ROOT / 'data/blobs')
    OUT.mkdir(exist_ok=True)
    for name, data in [('catalog.json', graph), ('review.json', {'authorization': 'User Dec12 scoped clean restoration',
        'source_sha256': sha, 'base_sha256': hashlib.sha256(BASE.read_bytes()).hexdigest(),
        'status': 'developer_reviewed_rehearsal_candidate_not_production_approval', 'facts': audit,
        'unrestored': ['150 old price records', '60 old image assets', 'old blanket document/health rules',
            'unverified oxygen and gift promises', 'Beijing conflicting old baseline'],
        'introduction_scope': 'Six concise seven-item Chinese sales packages; not restoration of all old 60 groups.'})]:
        path = OUT / name
        content = json.dumps(data, ensure_ascii=False, indent=2)
        if path.exists() and path.read_text('utf8') != content:
            raise ValueError('Preserve previous review: ' + name)
        path.write_text(content, encoding='utf8')
    print(json.dumps({'source_facts_reviewed': len(audit), 'selected_source_facts': sum(bool(x['restored_quotes']) for x in audit),
        'introductions': len(graph['introductions']), 'prices': len(graph['prices'])}))


if __name__ == '__main__':
    main()
