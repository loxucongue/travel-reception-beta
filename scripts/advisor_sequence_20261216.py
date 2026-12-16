"""Compile a revised sales rehearsal in the SAME allocation. No automatic expansion."""
import argparse
import asyncio
from copy import deepcopy
from itertools import groupby
from pathlib import Path
from types import SimpleNamespace

from beta.catalog_actions import read_call
from beta.catalog_release import compile_catalog_release
from beta.catalog_service import CatalogService
from beta.source_reply import approved_coverage
from beta.config import digest
from scripts.advisor_trial_20261216 import (
    AUTH, CAP, DIGEST, FIRST, FOLDER, MORE, TASK, URL, WORK,
    build, ensure_allocation, existing, freeze_rehearsal, read, write,
)
from scripts.tibet_advisor_20261216 import proof

HERE = Path(__file__).resolve()
NEXT = FOLDER/'retest'

# Keep a single source of conditions. This routine compiles from the public view
# of a fixed release. It does not look at customer utterances or select a route.
def stay_order(itinerary):
    sequence = itinerary.get('overnight_sequence', {})
    if sequence.get('status') != 'success' or not sequence.get('same_label_after_gap_nights'):
        return
    days = itinerary.get('days', [])
    if len(days) < 3 or days[-1]['overnight']['state'] != 'unknown':
        return
    nights = days[:-1]
    if any(day['day'] != n or day['overnight']['state'] != 'known'
           or not day['overnight'].get('evidence') or not isinstance(day['overnight']['value'], str)
           or not day['overnight']['value'].strip() for n, day in enumerate(nights, 1)):
        return
    rows, evidence = [], []
    for label, group in groupby(nights, key=lambda day: day['overnight']['value']):
        span = list(group)
        start, end = span[0]['day'], span[-1]['day']
        number = str(start) if start == end else f'{start}～{end}'
        rows.append(f'第{number}晚 {label}')
        for day in span:
            evidence.extend(day['overnight']['evidence'])
    return ('參考住宿依時間順序列出，同一地點再次出現要分段看。'
            '住宿地相同不能推定走同一條路、酒店等級或實際入住。' + ' → '.join(rows), evidence)


# Reviewed for Chinese sales simulations only. These are the two original fee
# descriptions with their headings removed; coverage_line supplies the headings.
FEE_COPY = {
    'au-cn-l8-clean-included': ('included', '包含', '入藏函等旅行文件、行程內門票及觀光車、拉日鐵路票、車、司機、中文導遊、接送、住宿及每日酒店早餐'),
    'au-cn-l8-clean-excluded': ('excluded', '不含', '往返西藏機票或火車票、午晚餐、小費、單房差、個人消費及行程外項目'),
}


def approve_fee_text(config, graph):
    product_id = 'au-cn-l8'
    product, = [e for e in graph['entities'] if e['id']==product_id]
    for fid, (topic, prefix, body) in FEE_COPY.items():
        fact, = [f for f in product['facts'] if f['key']==topic]
        if (fact['id'] != fid or fact['value'] != prefix + body or not fact['evidence']
                or fact['audience'] != 'customer' or fact['status'] != 'approved'):
            raise ValueError('Changed or non-public fee wording')
        fact['value'] = body
        fact['evidence'].append(proof(HERE, fid))
    public = CatalogService(graph,mode='sales').entities[product_id]
    for fid, (topic, _, body) in FEE_COPY.items():
        fact, = [f for f in public['facts'] if f['key']==topic]
        if fact['value'] != body or fact['id'] != fid or not fact.get('qualifying_facts'):
            raise ValueError('Public coverage needs qualified evidence')
        config['direct_text_approvals'].append(dict(mode='sales', product_id=product_id,
            language='zh', fact_id=fid, public_digest=digest(fact)))
    if set(approved_coverage(config, 'sales', public, 'zh')) != {'included','excluded'}:
        raise ValueError('Standalone fee text unavailable')


# The offline transformation can be regression-tested against v19. The paid
# manifest below remains pinned to its original, closed allocation.
RECOMPILED_SOURCE = 'ebb002a3b533ce64c561306864954696b6a547178d95c6ec340e2266269d55af'


def revise(snapshot):
    if (snapshot['digest'] != RECOMPILED_SOURCE or
            digest({k:v for k,v in snapshot.items() if k!='digest'}) != RECOMPILED_SOURCE
            or not snapshot['trial_only']):
        raise ValueError('Changed source release')
    config, graph = deepcopy(snapshot['config']), deepcopy(snapshot['catalog'])
    for route in graph['entities']:
        if route['kind'] != 'route' or route['status'] != 'approved':
            continue
        scopes = [f for f in route['facts'] if f['key']=='service_scope' and f['audience']=='customer'
                  and f['status']=='approved' and f['scope']['product_ids']==[route['id']]]
        if len(scopes) != 1:
            continue
        response = read_call(snapshot,'read_catalog',{'ids':[route['id']], 'detail_level':'complete'},mode='sales')
        if response['status'] != 'success' or not response['items']:
            continue
        item = response['items'][0]
        limit = scopes[0]
        if item['id'] != route['id'] or not any(f['id']==limit['id'] for f in item['facts']):
            continue
        order = stay_order(item.get('itinerary',{}))
        if not order or len(limit['value']) + len(order[0]) > 420:
            continue
        limit['value'] += order[0]
        for ref in [*order[1], proof(HERE, route['id']+'/reference_nights')]:
            if ref not in limit['evidence']:
                limit['evidence'].append(ref)

    approve_fee_text(config, graph)
    consult = config['scoped_methods']['sales_consultation']
    if consult['service_modes'] != ['sales'] or consult['status'] != 'candidate':
        raise ValueError('Different sales scope')
    consult['instructions'] = """用第一人稱。先判斷客人這句是補充、提問、表達期待，還是準備做決定。短短補充同行關係，接住那個細節，聊一個一起玩的畫面就好。有人說想慢慢走，就先聊最貼近他期待的體驗，費用等他問。顧慮記 concerns，共同決策人記 decision_participants，各自要有客人原話。要和別人商量時，先給一句方便轉傳的取捨，再看 contact 方法。
只用與眼下問題相關的事實。需要說先後順序時按同產品 product_limits_for_reply 逐晚核對，連住用實際第幾晚表達。旅館名稱不能推斷設施或品質。問行動不便，先說哪段要移動、哪裡還得確認，必要時問平常需要什麼協助。保留個人適行未知。
有完整介紹的按 introduction 進度。人數有範圍先照範圍；條件同價說一次就好，只有能改變當前建議才補問並記 asked_for。可報名、人數達標、指定日期確認有位要分開。導遊、用車看相應人數條件。客人帶來的廣告期別是詢問方向，出發依據看該產品團期。報價時 party_min 和 party_max 只是計價檔，人數門檻看 group_terms，指定日期是否有位看 availability。核價用 quote 和 reply，個別明細缺少獨立展示依據時仍可單獨出示原報價卡。試算其他人數 query_scope=reference。看 calendar_distances、reference_start_to_local_end，另核往返。要人核價用 concerns 的 request_review，承諾回覆用 consultation 的 commitment，工作進度看 work_status。"""
    consult['evidence'].append(proof(HERE,'consultation'))
    config['skills']['reengagement']['instructions'] = """A timer gives no new guest intent. Think of the last question or interest expressed by the guest. Offer one useful new detail in their language or wait. After an introduction with no further information, an unseen view or a practical detail can help; a fee catalogue or another survey rarely does. Compare with prior replies and photos. Keep route, dates, party and service conditions together. Use the actual night numbers when relevant. If a suggestion would repeat, speculate, seek contact again or press after a pause, wait."""
    config['skills']['pricing']['instructions'] = (
        'Quote a requested estimate or comparison for the current route, dates and party. Use reply with '
        'quote_source_id. If a requested field is unavailable, keep the quote and omit that field. '
        'A rate band describes who pays the same price. Read the separate group_terms and availability '
        'for minimum departure size and confirmation. Use notice_calculation for fare cutoffs. A separate '
        'group may allow more flexible dates but only a matching price establishes savings. Explain '
        'what changes for their budget and keep optional supplements conditional.')
    candidate = compile_catalog_release(config, graph, trial=True)
    for key in ('model_spec','rules','tool_contracts','execution_contract'):
        if candidate[key] != snapshot[key]:
            raise ValueError('Runtime drift')
    if any(snapshot['catalog'][k] != candidate['catalog'][k] for k in snapshot['catalog'] if k!='entities'):
        raise ValueError('Unrelated business change')
    return candidate


def prepare():
    ensure_allocation()
    original = read(FOLDER/'trial/manifest.json')
    if original['digest'] != DIGEST or build()!=read(WORK/'candidate.json'):
        raise ValueError('Source trial drift')
    snap = revise(read(WORK/'candidate.json'))
    freeze_rehearsal(FOLDER, 'retest', original['cases'], snap, CAP, AUTH, TASK,
                     [HERE, FOLDER/'trial/manifest.json', WORK/'candidate.json'])
    write(NEXT/'candidate.json', snap)


def run(ids):
    ensure_allocation()
    allowed = set(FIRST)
    if set(ids) & set(MORE):
        gate = read(FOLDER/'retest-review.json')
        if (not gate['improved'] or gate['critical'] or gate['digest']!=read(NEXT/'manifest.json')['digest']
                or not all(gate['review'].get(str(i)) and read(NEXT/'D'/f'{i}-B-2.json').get('customer_tape_complete')
                           for i in FIRST)):
            raise ValueError('Development review required')
        allowed.update(MORE)
    if not ids or not set(ids) <= allowed or any((NEXT/'D'/f'{i}-B-2.json').exists() for i in ids):
        raise ValueError('Check prior attempts and permitted cases')
    existing.CAPS[2] = CAP
    opts = SimpleNamespace(ids=list(map(str, ids)), stage=3, repeat=[2], version='trial', observe_silence=True)
    asyncio.run(existing.execute(opts, NEXT, URL))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['prepare','run'])
    parser.add_argument('ids', nargs='*', type=int)
    args = parser.parse_args()
    if args.action=='prepare':
        prepare()
    else:
        run(args.ids)
