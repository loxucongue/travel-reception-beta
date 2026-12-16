"""Compile the reviewed Tibet rehearsal. No network, activation or ledger writes."""
import hashlib
import json
import os
from pathlib import Path

from beta.catalog_release import compile_catalog_release
from beta.config import digest
from scripts.tibet_fare_review_20261216 import apply_fares

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/'private/sales-acceptance-20261215/language/trial'
OUT = ROOT/'private/tibet-practice-20261216'
METHOD = ROOT/'seed/tibet-advisor.zh.md'
AUDIT = ROOT/'docs/tibet-practice-sources-20261216.json'
PIN = '4c768118b7fdf166b8693e10d6754203e7f177020ad8fa3e69f588fecffaeeff'
SALES_MODES = ['sales','au_chinese','en_advisor']

CONTACT = """想看資料先在這裡交付。只回答同行關係，接續原話題，不急著邀請。完整介紹後又補月份、實際人數，說想考慮，這時適合第一次邀請。例如「我可以把您這幾位要比較的時間和費用放在一起，方便大家看～方便加一下您的 LINE 嗎？」若要自己再聯絡或已有邀請，簡短收尾。客人已看過行程或報價、正在商量是否參加，若能幫他轉達或比較，優先給一個還沒說過的重點，再輕邀一次把具體資料傳給他。無須先追問朋友為什麼猶豫。例「我可以把哪幾天移動比較多、哪幾晚能連住整理成一小段，您直接轉給朋友看就好～方便加一下您的 LINE 嗎？」按當前渠道和語言改寫。只問一件事。單純嫌貴先說清價值，先忙、誤觸或已有下一步就留空間。
邀請前看歷史。已邀未答、已提供、拒加或只在此聊就留在此處幫忙；停止聯絡立即尊重。首次邀請用 present(kind=contact_invitation,customer_message=完整回覆)，同時引用報價用 kind=reply 加 invitation。普通文字不記邀請。update_communication 分項引用原話，偏好、外聯同意和主動追蹤分開。帳號用 provided 待核，對方自述已加才用 customer_reports_added。未核圖片只確認收件。取碼中就等。收到資料用 contact_receipt，自己接續，不讀回帳號。邀請不代表同意，不代替交接。客人明確要求交接或有適用強制規則才 handoff。"""
REVIEW = """Only for a scheduled review. A timer adds no evidence of work or availability.
Read the guest’s words and the last seller messages, including the last follow-up. Use visible receipts and prior pictures.
Prefer one new photo from additional_pictures with a short reason, or a single concrete fact that resolves an expressed doubt. If the guest has no new need, wait. A stop name alone never establishes a benefit, reservation or risk level.
A quoted guest might benefit from a portable comparison if an invitation is allowed and has never been made. Respect silence after an invitation. Never chase unanswered questions or infer rooms, prices or consent.
Keep it short, continue in their language. For a pause, stop, someone taking action, or nothing genuinely new, wait."""
CONSULT = """用第一人稱接著聊。優先答新問題。客人在想像旅行，挑一個符合他的畫面，說清為什麼適合他。獨旅是同行情況，沒有問費用就先聊體驗，別主動核價。concerns 只記客人提出的具體疑問或擔心，原句要能說明顧慮。只說年齡、同行關係、健康狀況是背景，不能據此猜他在怕什麼。客人開始與親友商量，直接給一兩句可轉傳的行程重點，再看 contact 方法。說好下一步、去取資料、誤觸、暫忙或道別，可短答或 wait。
顧慮用一項有依據的新細節回應。連住看 stay_pattern 的 reference_label，房型待核。年齡、證件、體力各自確認。人數保留原範圍。只追問真正影響眼前建議的一件事，用 asked_for。跳過的問題留給以後。導遊語言僅在客人問起或影響方案時談。日期更正更新同一事件。住宿晚數看 documented_night_count。看 calendar_distances 核對提前日數。警惕到達與上車衝突；當地日期用 planning 和 reference_start_to_local_end。只補人數時接續介紹，問價才 quote 和 reply。
答應後續回覆用 consultation 的 commitment 留原句。客人明確要核價且無適用價格，用 concerns 的 request_review 記下原問題。尚待確認就說「這部分還要按日期確認」。記錄待辦不代表交辦、已查或正在查，實際進度看 work_status，未問進度時直接談方案。"""


def proof(file, pointer):
    return dict(source_kind='operator_review', source_id=file.name, pointer=pointer,
                sha256=hashlib.sha256(file.read_bytes()).hexdigest())


def configure(draft):
    cfg = draft['config']
    graph = draft['catalog']
    methods = cfg['scoped_methods']
    for key, body in [('sales_consultation', CONSULT), ('sales_contact', CONTACT)]:
        item = methods[key]
        if item['service_modes'] != ['sales'] or item['status'] != 'candidate':
            raise ValueError('Sales review scope changed')
        item.update(instructions=body, evidence=[proof(Path(__file__),key),proof(AUDIT,key)])
    cfg['skills']['reengagement']['instructions'] = REVIEW
    cfg['skills']['pricing']['instructions'] = (
        'Price only a requested comparison or estimate. For the current route, party, group type and date, '
        'check the calendar then quote. Compare like for like. Use reply with the matching quote_source_id. '
        'If party size changes, explain the per-person change without repeating the full inclusion list. '
        'Keep optional room charges conditional. No public rate means an open question, not work in progress.')
    cfg['skills']['discovery']['instructions'] = (
        'Use the guest’s interests to choose a concrete experience even before dates are known. '
        'If they want to relax, illustrate a slower day before gathering details. Search alternatives when dates conflict. '
        'Check local_duration_directory, read the variant and show what changes. Respect hard constraints. '
        'A recommendation is not a selection. A suggested extra day does not establish price or availability.')
    # Keep the mode-specific contact handling for the other markets.
    cfg['modes']['au_chinese']['contact_followup_minutes'] = 180
    cfg['modes']['au_chinese']['response_style'] += (
        ' Prefer WhatsApp or WeChat. For an unsolicited follow-up invitation after a quote, '
        'use the configured contact_invitation delay with after_response. Do not bundle it with the quote. '
        'Respect guests who ask to exchange contact details themselves.')
    cfg['modes']['en_advisor']['response_style'] += ' Offer a useful shareable detail before asking for contact. Follow the guest’s preferred channel.'
    graph['rules'].append(dict(id='tibet-sales-advisor',key='destination_advisor',kind='method',
        scope={'destination_ids':['tibet'],'service_modes':SALES_MODES},
        value=METHOD.read_text('utf8').strip(),status='approved',audience='customer',
        evidence=[proof(METHOD,'西藏顾问'),proof(AUDIT,'T/K/P/Q')]))
    # Facts stay on the correct product; editorial wording is never used to
    # change amounts, validity or permissions in a destination skill.
    # The importer added an internal asset label. Keep the original source and
    # association, expose a customer-facing description to the rehearsal.
    suffix='：业务参考图片，具体安排以所选产品为准。'
    tibet={r['id'] for r in graph['entities'] if r['kind']=='route' and r['destination_ids']==['tibet']}
    for m in graph['materials']:
        if tibet.intersection(m['entity_ids']) and m['caption'].endswith(suffix):
            title=m['caption'].removesuffix(suffix)
            number,_,subject=title.partition('. ')
            m['caption']=(subject if number.isdigit() and subject else title)+'（参考图片）'
            m['evidence'].append(proof(Path(__file__),m['id']))
    for term in graph['financial_terms']:
        if term['id']=='jiangnan-single':
            term['description']='單房差參考 CNY 1,100，具體房型、日期和計價單位需確認。'
            term['evidence'].append(proof(Path(__file__),'jiangnan-single'))
        if term['id']=='jiangnan-tip':
            term['description']='導遊兼司機小費建議每天 CNY 30，五天 CNY 150。按人或按團仍待確認。'
            term['evidence'].append(proof(Path(__file__),'jiangnan-tip'))
    for e in graph['entities']:
        if e['id']=='jiangnan-5d':
            for fact in e['facts']:
                if fact['key']=='planning_scope':
                    fact['value']='可以討論額外的遊覽安排。五日遊以原行程為準，調整前須分別確認車程、預約和額外費用。'
                    fact['evidence'].append(proof(Path(__file__),'planning_scope'))


def build():
    base = json.loads((BASE/'candidate.json').read_text('utf8'))
    if base['digest'] != PIN or digest({k:v for k,v in base.items() if k!='digest'})!=PIN:
        raise ValueError('Review the source release')
    profiles = json.loads((BASE/'profiles.json').read_text('utf8'))
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    draft=apply_fares(base)
    configure(draft)
    from scripts.tibet_intros_20261216 import arrange_introductions
    arrange_introductions(draft)
    current=compile_catalog_release(draft['config'],draft['catalog'],trial=True)
    if (current['model_spec'] != base['model_spec'] or current['model_spec']['model']!='deepseek-flash'
            or not current['trial_only'] or current['config']['policy']!=base['config']['policy']
            or current['tool_contracts']!=base['tool_contracts']):
        raise ValueError('Provider, execution limits or tools changed')
    return current


def freeze_candidate(target, candidate):
    """Never truncate a prior rehearsal, even if the pinned digest is unchanged."""
    payload = json.dumps(candidate, ensure_ascii=False)
    target.parent.mkdir(exist_ok=True, parents=True)
    try:
        stream = target.open('x', encoding='utf8')
    except FileExistsError:
        if json.loads(target.read_text('utf8')) != candidate:
            raise ValueError('Keep the frozen candidate intact. Use a separate candidate folder.')
        return
    with stream:
        stream.write(payload)


def main():
    snap=build()
    freeze_candidate(OUT/'candidate.json', snap)
    print(snap['digest'],len(snap['catalog']['prices']))


if __name__=='__main__':
    main()
