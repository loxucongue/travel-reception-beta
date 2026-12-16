"""Compile the next local candidate from the reviewed catalogue. No live activation."""
from copy import deepcopy
import json
import os
from pathlib import Path

from beta.catalog_release import compile_catalog_release
from beta.config import digest
from scripts.tibet_advisor_20261216 import BASE, OUT, proof
from scripts.tibet_fare_review_20261216 import _fact

PARENT = 'dbfa023d8d386a7b0a6d5ffa8e9ee67c076ee56a961567d2dae65b2164fb0c1c'
SOURCE = OUT / 'reviewed-candidate.json'
WORK = OUT.parent / 'advisor-decisions-20261216'
SOURCE_SCRIPT = Path(__file__).resolve()

# Subject only to review. Methods describe how to decide. No example contains
# a ready-to-copy contact request, a customer price or a promised service.
CONTACT = """先看客人自己說了什麼。兩種情境要分清：
補充誰同行、問一個細節，接著聊這件事。結伴和需要轉達是兩回事。只說「跟同學」時，聊一個大家能一起體驗的亮點就夠了。
已看過介紹或費用，正要比較、討論或回去考慮，先給一個可直接轉發的新重點。例如把兩種安排的取捨用一句話說清楚。有更完整的內容值得帶走，當下可輕邀一次，說明傳什麼、怎麼幫他省事，讓他自選。不另追問。若客人說需要時會自己聯絡，就讓他決定時間。
先查之前說過什麼。已邀、已留、拒絕換平台或在取碼，繼續在這裡解決問題。停止聯絡立即尊重。客人詢問公司資訊時回答所問，提供官方聯繫方式和索取個人聯繫方式分開。
邀請用 present(kind=contact_invitation,customer_message=完整回覆)，帶報價用 kind=reply 的 invitation。偏好、同意外聯和允許跟進用 update_communication 分開記。帳號只記 provided，客人自述加了才記 customer_reports_added。未核圖只確認收件。收到資料用 contact_receipt 簡短回應，不讀回帳號。客人明確要求換人或符合強制規則才 handoff。"""

CONSULT = """用第一人稱，回應客人當下最想弄清的事。客人談旅行期待，挑一個適合他的畫面。只有同行關係、年齡或健康描述，保留背景即可。concerns 記他親口表達的顧慮，decision_participants 記他說明由誰參與決定，分開取證。遇到猶豫，給一個實際取捨，是否邀請看 contact 方法。先忙、誤觸、道別或已約好下一步可短答或 wait。
看 product_limits_for_reply 和當前產品，回答到有憑據的地方。能報名、達最低人數、某天成團有位是三件事。人數先用已知範圍，只有會改變當下建議才追問一件並記 asked_for。車輛按對應人數條件核實，景點停留要看當天安排。問行動不便，先說這段怎麼走和哪裡還不確定；需要進一步判斷時，問平常需要什麼協助。可對照兩條路的活動，保留個人適行未知。
選線後按 introduction 進度介紹。詢價看同一產品、日期、團型，用 quote 和 reply，試算其他人數用 query_scope=reference。日期更正更新同一事件。提前日數看 calendar_distances，當地起訖看 planning 和 reference_start_to_local_end，另核往返。連住看 stay_pattern 的 reference_label。需核價用 concerns 的 request_review。答應後續回覆用 consultation 的 commitment。查詢進度看 work_status，記下來不代表已在查。"""

SILENCE = """This is an optional service decision. Compare earlier answers and photos with the last guest need. Decide what the guest could actually do with one new detail. For example compare two concrete travel days, or show an unseen view that helps them choose. Keep the guest's language. Check route, date and party conditions even for a brief caption. Use public descriptions and keep a suggestion distinct from confirmed arrangements.
When there is no relevant difference to share, the guest asked for space or they are taking the next step, wait. A new photo alone is not a reason to interrupt. Respect past invitations and unanswered questions. A timer supplies no evidence of new work, suitability, availability or consent."""

# These are reviewed catalogue IDs, never routes selected by matching chat text.
BINDINGS = {
    'au-cn-p11': ['au-cn-p11-f4', 'au-cn-p11-clean-travel_pace'],
    'au-cn-p9': ['au-cn-p9-f4', 'au-cn-p9-clean-travel_pace'],
    'au-cn-w8': ['au-cn-w8-clean-group_terms', 'au-cn-w8-f1'],
    'au-cn-l8': ['au-cn-l8-clean-included', 'au-cn-l8-clean-group_terms'],
    'jiangnan-5d': ['jiangnan-5d-f1', 'jiangnan-5d-f13'],
}


def revise(parent):
    if (parent.get('digest') != PARENT or
            digest({k:v for k,v in parent.items() if k != 'digest'}) != PARENT or not parent['trial_only']):
        raise ValueError('Recheck parent catalogue, scope and evidence')
    cfg, graph = deepcopy(parent['config']), deepcopy(parent['catalog'])
    for key, body in [('sales_consultation', CONSULT), ('sales_contact', CONTACT)]:
        method = cfg['scoped_methods'][key]
        if method['service_modes'] != ['sales'] or method['status'] != 'candidate':
            raise ValueError('Different market or approval state')
        method.update(instructions=body, evidence=[*method['evidence'], proof(SOURCE_SCRIPT,key)])
    cfg['skills']['reengagement'].update(instructions=SILENCE, auto_events=['scheduled_review'])
    cfg['skills']['introduction']['auto_events'] = ['guest_message']
    # Explicit selection of an extra method still goes through the tool and its permissions.
    routes = {r['id']: r for r in graph['entities'] if r['kind']=='route'}
    for rid, targets in BINDINGS.items():
        route = routes[rid]
        facts = {f['id']:f for f in route['facts'] if f['status']=='approved' and f['audience']=='customer'}
        if rid=='au-cn-p9':
            limit = _fact(rid,'service_scope',
                '這份九日線資料提供行程及沿途休息安排，未核實各景點步行距離、無障礙設施、輔具支援或個人是否適合。',
                [*(e for fid in targets for e in facts[fid]['evidence']), proof(SOURCE_SCRIPT, rid)])
            route['facts'].append(limit)
        else:
            limit, = [f for f in facts.values() if f['key']=='service_scope']
        if limit['scope']['product_ids'] != [rid]:
            raise ValueError('Conditions must be product-specific')
        for target in targets:
            fact = facts[target]
            fact.setdefault('qualifier_fact_ids', []).append(limit['id'])
    candidate = compile_catalog_release(cfg,graph,trial=True)
    if (candidate['model_spec']['model']!='deepseek-flash' or not candidate['trial_only'] or
        any(candidate[k]!=parent[k] for k in ('model_spec','rules','tool_contracts')) or
        any(candidate['config'][k]!=parent['config'][k] for k in ('policy','modes','tools','direct_text_approvals'))):
        raise ValueError('Model, tool, permission or policy changed')
    return candidate


def build():
    profiles = json.loads((BASE/'profiles.json').read_text('utf8'))
    os.environ['MODEL_PROFILES'] = json.dumps(profiles)
    return revise(json.loads(SOURCE.read_text('utf8')))


if __name__ == '__main__':
    current=build()
    WORK.mkdir(parents=True,exist_ok=True)
    target = WORK/'candidate.json'
    if target.exists() and json.loads(target.read_text('utf8'))!=current:
        raise ValueError('Keep prior evidence and freeze a new attempt separately')
    target.write_text(json.dumps(current,ensure_ascii=False),encoding='utf8')
    print(current['digest'])
