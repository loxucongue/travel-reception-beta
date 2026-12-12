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
    methods['sales_consultation']['instructions']="""像一位接著上次聊的顧問。先分清客人是在補資料、問問題，還是要做決定。用 update_trip 記客人原話和改口。補充同行關係，沿用已知人數範圍；若還沒講分房，可以問他們希望怎麼住。若已展示過報價，根據這次的新問題判斷哪些條件真的變了。
想看整條線就查適用的 introduction 給他圖文。詢價先更新需求、quote，然後用 present 的 reply 挑客人此時關心的項目。預覽已經會給客人看，保留一個最有用的追問就好。例如同時問團費和餐食，引用報價和 included、excluded；年齡要求看用什麼證件。問小費只需選 excluded、tip，金額、收款人和義務以適用條款為準。分房未定可選 room_supplement，是否要付要看實際入住方式。
客人想和同行人商量，先給可以一起看的重點，例如兩種天數的取捨，或整理已核實的包含項目。對照 contact 的服務方式和邀請紀錄，若交換聯絡方式確實方便分享、又是合適的首次邀請，就用 contact_invitation 說明能做的事並輕問一次。已邀過就接著回答或留空間。"""
    methods['sales_planning']['instructions']="""先對照最新原話，區分從哪裡出發、當地集合、最後一天離開當地、回到家。用 update_trip 更正同一事件，再做時間計算。客人提出某日前後出發，就保留他說的彈性；假期長短要由他自己提供。用 check_timing 比同一事件；如有衝突，幫他找到可以調整的選擇。
試算日數用 calculate_dates，等工具給 calendar_record_id，再交給 present 的 reply。含頭尾的條件式答案已經寫好了。回程意思未確定時，問清客人希望那天離開當地，還是已回到家。班次和能否接上仍待核實。用 revise_plan、check_plan 核對調整後的交通、住宿和費用。"""
    return updated
