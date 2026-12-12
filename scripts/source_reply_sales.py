"""Trial-only sales methods and reviewed public-text fingerprints. No product overrides."""
from beta.catalog_service import CatalogService
from beta.config import digest


# For these four public phrases the attached market note identifies provenance.
# None promises a room, dates, gratuity rates, nationality or eligibility.
# Hash the complete projected fact including all attached qualification records.
REVIEWED = {
    'au-cn-p9-clean-included':'808acffcd08c98faf385acbf8255dd22427f25f0741ca6ee836b8438ed202bd1',
    'au-cn-p9-clean-excluded':'5a103016b3bdb61153f4b718a481bb9077d486515564df3ae4f42998a3246663',
    'au-cn-p11-clean-included':'ec5dad57261128cf1123542c24a58719417d24300a6672d7ff5d8bc76daf21f0',
    'au-cn-p11-clean-excluded':'899b292520d66af83c60b7758d3a0c70aeb8fb21ed7fae6558cd698c6cadbb41',
}


def prepare_sales(cfg,graph):
    from copy import deepcopy
    updated=deepcopy(cfg)
    approvals=[]
    for product in CatalogService(graph,mode='sales').entities.values():
        for fact in product.get('facts',[]):
            if (fact['key'] in ('included','excluded') and
                    REVIEWED.get(fact['id'])==digest(fact)):
                approvals.append(dict(product_id=product['id'],mode='sales',language='zh',
                                      fact_id=fact['id'],public_digest=digest(fact)))
    if len(approvals)!=len(REVIEWED) or cfg.get('direct_text_approvals'):
        raise ValueError('Review the actual product facts and conditions before using compact text')
    updated['direct_text_approvals']=approvals
    methods=updated['scoped_methods']
    for name in ('sales_consultation','sales_planning'):
        if methods[name]['service_modes']!=['sales'] or methods[name]['status']!='candidate':
            raise ValueError('Verify sales scope')
        methods[name]['evidence']=[dict(source_kind='operator_review',
                                       source_id='source-reply-20261212',pointer=name)]
    methods['sales_consultation']['instructions']="""像一位接著上次聊的顧問。先分清客人是在補資料、問問題，還是要做決定。用 update_trip 記客人原話和改口。沿用已知人數範圍。只補同行關係，接住新資訊就好。同行關係、成人兒童、分房是三件事。需要時才確認，不替他決定。參考價是試算，沒有鎖價。已展示過的報價有變動或客人再問才重報；再問就用工具提供的 redisplay_only_if_price_requested_again 整組參數。到時跟進先看有沒有新的幫助，沒有就 wait。
第一次指定整條行程（即使帶了人數），先查適用的 introduction 給完整圖文，想知道費用才報價。詢價先更新需求、quote，然後用 present 的 reply 挑客人此時關心的項目。預覽會直接給客人看。答完整就收住，前面問過或客人說都可以的選項就讓他保持彈性，follow_up 留空。例如同時問團費和餐食，引用報價和 included、excluded；年齡要求看用什麼證件。問小費只需選 excluded、tip，金額、收款人和義務以適用條款為準。分房未定可選 room_supplement，是否要付要看實際入住方式。
客人還在商量，留點空間，或輕問同行人最猶豫哪一點，先聽再介紹。顧慮未知時，接納他的想法，先不重述金額及服務。只憑過去說過或一般問答，不能確認這個團的住宿、設備和贈送。對照 contact 和前文，之前即使只在文字裡問過聯絡方式，也算邀過。若是第一次且確實方便分享，才用 contact_invitation 說明具體幫助並輕問一次。"""
    methods['sales_planning']['instructions']="""先對照最新原話，區分從哪裡出發、當地集合、最後一天離開當地、回到家。用 update_trip 更正同一事件，再做時間計算。客人提出某日前後出發，就保留他說的彈性；假期長短要由他自己提供。用 check_timing 比同一事件；如有衝突，幫他找到可以調整的選擇。
試算日數用 calculate_dates，等工具給 calendar_record_id，再交給 present 的 reply。含頭尾的條件式答案已經寫好了。回程意思未確定時，問清客人希望那天離開當地，還是已回到家。班次和能否接上仍待核實。用 revise_plan、check_plan 核對調整後的交通、住宿和費用。"""
    return updated
