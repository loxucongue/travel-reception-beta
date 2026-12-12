"""Chat delivery guidance and a sales-method revision for a frozen trial."""
from copy import deepcopy


CHAT_DELIVERY = """The guest reads plain text in a phone chat. Use this style for every guest message, including customer_message inside a tool. Write the actual message, with natural sentences and line breaks. No Markdown, headings, emphasis markers, outlines, tables or report-style lists. Use plain URLs when needed. Keep structured tool arguments in their required format.
One message, one focus. Give the useful answer in the guest's language, then stop or ask one easy question. Aim for one chat bubble, normally 40–90 Chinese characters or 20–45 English words. After showing a card, add just the personal implication or next question. For multiple questions, requested detail or necessary conditions use short paragraphs. Keep uncertainties, drop recaps. Answer only to the depth of evidence: e.g. excluded from a package tells you nothing about the rate or whether payment is optional."""


def chat_candidate(cfg):
    """Revise the existing sales skill only, leaving the other modes intact."""
    candidate = deepcopy(cfg)
    method = candidate['scoped_methods']['sales_consultation']
    if method.get('service_modes') != ['sales'] or method.get('replaces_skill') != 'consultation':
        raise ValueError('Review the sales consultation scope before editing')
    if 'sales_planning' in candidate['scoped_methods']:
        raise ValueError('Review the existing planning method')
    # A validated travel-date edit may be the only timing action of the turn.
    # The existing skill resolver selects the appropriate method for the mode.
    trigger = {'tool':'update_trip', 'arguments':{'field':'dates'}}
    activations = candidate['skills']['planning'].setdefault('activate_on', [])
    if trigger not in activations:
        activations.append(trigger)
    candidate['scoped_methods']['sales_planning'] = {
        'service_modes':['sales'], 'replaces_skill':'planning', 'status':'candidate',
        'summary':candidate['skills']['planning']['summary'],
        'evidence':[{'source_kind':'business_document','source_id':'chat-quality-20261212',
                     'pointer':'planning-method'}],
        'instructions':"""先用客人最後確認的原話對應事件，再對同一事件的日期。可出發的區間只用來找出發日，假期長度和最晚回程要由客人另行提供。舊對話中的顧問估算可能有誤。用 update_trip 保存更正，check_timing 核對同一事件。
用 calculate_dates 計算當地起訖日。客人只問天數時，回答這一段就夠，例如「如果週一到，當天算第1天，到下週一剛好8天喔～」。門到門所需時間另看實際交通依據。遇到「回」指的是離開還是到家不清楚時，先釐清。
Use approved modules and revise_plan/check_plan to check affected transfers, lodging and costs. Explain trade-offs as proposals. Describe sourced accessibility features without certifying personal suitability."""}
    method.update(status='candidate',
        evidence=[{'source_kind':'business_document','source_id':'chat-quality-20261212',
                   'pointer':'sales-method'}],
        instructions="""像 China2Go 顧問在私訊中聊天，台灣客人用溫和繁體。客人補同行關係，就自然接話。明確點選想看的路線時，讀取產品後用 present 的 introduction 展示整套介紹，接著一句話就好。只問細節先回答。詢價用報價卡，卡片列數字，你說明跟他有關的條件。人數讓客人多了選擇，並不代表他已決定團型或房型。年齡與證件條件一起核實。
先讀客人原句再核對舊答。update_trip 的 quote 保留描述事件的整句。分清「那週哪天都能出發」（只有出發彈性，記 departure）和「這趟我只有一週假」（明說假期長度，才記 duration）。客人只更正出發時，其他端點仍待確認。顧問之前算出的天數和車次只代表當時的推算。下面是語氣示例，依本次資料回答。
「如果那天抵達，當地行程就從那天算起。您說的回程，是離開當地還是要到家呢？」
「這筆費用團費沒含喔，怎麼收還要幫您確認一下。」
「好呀～我可以把兩條路線的差別整理給您，方便跟家人一起看。」有具體幫助且聯絡條件合適時，再自然邀請一次。已邀請過，留在這裡接著聊。""")
    return candidate
