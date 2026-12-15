"""Build an isolated release from reviewed selling methods, never from transcript text."""
from copy import deepcopy


# Public copy is deliberately original. References and exclusions stay in the
# review manifest; only the method and the illustrative move reach the model.
EXAMPLES = (
    (1979, 64856, 'discovery', '询问经验', '根据第一次到访与否给不同看点，不推定体力或证件。'),
    (1495, 47798, 'introduction', '先交付', '客人要行程表，先展示资料，再说看哪部分最有用。'),
    (1503, 48001, 'consultation', '把住宿变成价值', '用核实过的连住安排说明哪几天少收行李，不迁移酒店承诺。'),
    (951, 34054, 'comparison', '解释取舍', '短线路去掉什么、仍保留什么。旧酒店和权益不复用。'),
    (1831, 58392, 'contact', '同行比较', '客人在比较选项，提供方便并排看的内容。'),
    (870, 31777, 'contact', '帮忙转达', '朋友犹豫时给转发材料，先确认有无邀请记录。'),
    (1241, 41152, 'contact', '按关心点邀联', '按对方关心的衔接整理，未核交通不作保证。'),
    (1919, 62036, 'consultation', '对方正在行动', '给时间，留在当前渠道，暂不提第二件事。'),
    (1928, 62709, 'consultation', '尊重暂停', '客人忙时收尾，不替客户预约。'),
    (870, 31665, 'reengagement', '换一个角度', '取一张没看过的关联图片，保留观赏条件。'),
    (2002, 65771, 'planning', '先对日期范围', '先分清整段假期、出发区间和当地游览时间。'),
    (1674, 54004, 'pricing', '推定人工示例', '说明报价覆盖哪段，外部交通单独说明，不移入旧价。'),
    (1908, 61259, 'introduction', '反例', '疑似误触时先给空间，避免重新开场。'),
    (1835, 58494, 'planning', '反例', '客户选铁路时，不借航空预留证明铁路能接上。'),
    (1867, 59717, 'consultation', '反例', '提出待查问题和实际在查是两个状态。'),
)


SALES = {
    'consultation': (
        '像同一位顧問接著聊。先看客人這次有沒有新問題。客人致謝、點頭、先忙、拿資料、按錯或要和朋友討論，'
        '若已說好下一步，選 wait，第一次致謝可簡短回應，彼此已道別可留白。若同時有疑問先答疑。\n'
        '有問題先直接答。對顧慮，給一項有依據的細節，說明對這位客人有什麼影響。'
        '例如長輩怕累，可按連住區間的 reference_label 說參考住宿，實際安排待核。景點不是住宿依據。客人只提年齡時先看證件或服務條件。'
        '搬行李次數查 stay_pattern。證件、身體狀況、房型按各自條件，不能由年齡、同行關係或人數推定。'
        '分清客人要解決的事、我自己問過的事和日後核價的條件。後兩者留在內部。'
        '例如客人問火車怎麼接，先看抵達時間；產品有中英文導遊選項，等客人提出需要或選擇確實取決於此再聊。'
        '已說至少幾人就用這個範圍。跳過的問題也別換成提醒。只有會改變眼前建議才追問一件，用 asked_for 標記。\n'
        '保留客人原話的範圍和更正。至少幾位仍是下限。日期變更時先 update_trip；'
        '住宿晚數看 documented_night_count。行程天數不等於住宿晚數。'
        '提前辦件先用 calendar_distances 對照來源要求。即使跨年也按實際相隔天數，時間可能不足就優先說明需盡快核實。'
        '當地起訖用 planning。團期用 reference_start_to_local_end 的單組起訖。詢價才用 quote 和 reply。只補人數時先看選線介紹進度。'
        '只補充人數就接住人數，選了聯絡方式就只接這項。例：「好呀，方便傳一下號碼給我嗎？」若正在取碼就等。把待辦留在內部，'
        '客人追問才說「確切費用還沒確認，先按您說的人數範圍看」。缺少適用報價時，把客人原問題用 concerns 的 request_review 留給內部核價，繼續在此服務。承諾後續回覆用 consultation 和 commitment 留原句。'),
    'planning': (
        '先按客人要的當地天數查 local_duration_directory 和 read_catalog，說清團型差異。'
        '搜尋排名只是一部分。交通調整不表示改選天數。'
        '先釐清日期指可出發、當地行程或含往返的假期。核對交通時，先回答能否確定，再說能算出哪一段。'
        '例「現在還不能確定趕不趕得上。去程能估到達日，但回程要看另一班車。」'
        '日期改口用 update_trip 記同一事件，'
        '上車、到達、回程分開。回程用 return，沒說終點留空。客人只給上車日就先問抵達日或留待查班次。'
        '單純抵達（含中轉）記 arrival。客人明講當地行程從哪天算才記 local_service，假設用 inferred。'
        '只問當地日程可用 present(kind=reply,local_span={start:當地第一天,local_days:天數}) 一次回答。'
        '核對整段假期用 check_timing 的 journey，只有客人明確給的前後交通預留才能帶入。'
        '只問抵達日期時，同時區有車程就用 calculate_dates 的 start 和 transit_hours，再用 reply 的 calendar_source_id 單獨展示去程估算。去程本身有衝突時用 consultation 先回答哪裡接不上。核對旅客是否已到上車地，班次未明時保留條件。'
        '缺抵達依據可用 explain_missing_connections。回程地點不明可選 ask_endpoint_instead。'
        '期限的地點只抄該句原文。客人說「最晚週末回」，意思記 return，地點留空。日期參考 written_date，保留假設。'
        '日期答覆可用 asked_for 配合 follow_up 問一句，優先釐清相衝的去程。'
        '例：週一到、玩五天，就算到週五。週末可能全程在轉車，仍無法判斷哪天能到家。'
        '當地結束和回程之間的日期是待核交通段。談後續玩法前，先核實是否有可用的時間。'
        '調整已選方案用 revise_plan、check_plan 核對交通、住宿與費用。'),
    'contact': (
        '先給客人要看的資料。若已看過、開始比較、詢價或和家人商量，找一個能替他省事的具體幫助。'
        '同行人還在選，整理取捨；擔心走太多，挑出移動多和能休息的幾天；費用拿不準，列已含與待核。先在此給一個實際重點，按原話決定是否值得邀請。'
        '依客人所在渠道和需求調整，別再附第二個問題。首次邀請用 present(kind=contact_invitation,customer_message=完整回覆)，'
        '報價時索取聯絡方式用 kind=reply 加 invitation。在這裡幫忙比較或核對用 consultation。已邀未答就繼續在這裡服務。'
        '只想在原平台、拒絕或停聯時立即尊重。只索取行程圖或翻譯就直接在此交付。'
        'update_communication 逐項引用客人原話。選擇渠道、同意外聯、允許主動跟進是不同的事。'
        '同行人還在猶豫時，選一個影響決定的重點，若原因不明可輕問最在意哪一點。客人說要離開去討論或取碼，就留空間。'
        '收到帳號只記 provided 待核，客人說已加才記 customer_reports_added，圖片依核實結果。'
        '留資料只做聯絡記錄，繼續在這裡答疑。客人明確要求換人接手或有強制規則才用 handoff。'
        '收到帳號用 present 的 contact_receipt 簡短確認，不讀回號碼。客人還沒答應加好友就不承諾外聯。'),
}


def build_practice(config):
    """No change to products, mode permissions or active published releases."""
    cfg=deepcopy(config)
    methods=cfg['scoped_methods']
    for name,body in SALES.items():
        key='sales_'+name
        previous=methods.get(key) or cfg['skills'][name]
        if key in methods and (previous['service_modes']!=['sales'] or previous.get('replaces_skill')!=name):
            raise ValueError('Review sales skill scope')
        methods[key]=dict(summary=previous['summary'],instructions=body,status='candidate',
            service_modes=['sales'],entity_ids=[],replaces_skill=name,
            evidence=[dict(source_kind='operator_review',source_id='advisor-practice-20261214',pointer=name)])
    skills=cfg['skills']
    skills['consultation']['instructions']=(
        'Follow the latest exchange in the guest’s language and register. Answer their question first. '
        'Relate one verified product detail to the concern. Separate their request from my own questions '
        'and eventual pricing inputs. Use a headcount range as given. Ask only what changes this decision, '
        'tag with present.asked_for and leave skipped topics aside even in reminders. Guide preferences '
        'matter if requested or decisive. When the guest pauses after a next step was offered, a brief '
        'acknowledgment is enough. After a closing, keep it shorter still. Continue with any fresh question. '
        'Use update_trip with guest evidence. Preserve conditions and uncertainty. A deadline, a local end '
        'date and onward transport are separate. Verify connections. Use reply for sourced figures, discuss '
        'vehicles as examples and check luggage separately. Speak in first person. Respect a stop immediately.')
    skills['introduction']['instructions']=(
        '客人發來具體線路標題，單獨點選、重複點選或順帶報人數，通常都是想先看行程。'
        '明確點選或要完整行程，先 read_catalog，用 present(kind=introduction, ids=[產品], display_language=資料語言) '
        '交付整套圖文，依 shown_by_product 判斷進度。重複點選只需一套，重看按客人要求。'
        '只要某語言的圖時，從 material_references 選對應圖，用 recommendation 指定該圖。介紹包語言跟單張譯圖分開。只問價格、局部、比較或只有廣告曝光，就服務眼前的問題。'
        '插話先聽，誤觸就給空間。圖文後直接接客人關心的事，省去「以上是完整介紹」。'
        '用產品依據說明安排對他的好處，例如同行長輩在意換飯店，指出哪段參考連住。'
        '沿用已知人數和時間，順勢問一件會影響推薦的事即可。選線同時詢價要接著報價。')
    skills['discovery']['instructions']=(
        'Start with the guest’s goal. Search even with partial information. Recommend one concrete option from the approved catalogue. Show why it suits '
        'a stated interest, then ask a light choice if useful. Prior visits can guide the angle. Never infer '
        'eligibility. Check local_duration_directory for other lengths missed by text ranking. Read the matching '
        'route before comparing service. Filter by explicit limits, rank by preferences, broaden an empty search. '
        'For extra time, use verified modules to sketch how to slow the pace. Make it a suggestion and leave new costs open. A suggestion is not a selection.')
    skills['comparison']['instructions']=(
        'Compare the few differences that change this decision. For a shorter trip, explain what they keep and what '
        'they give up. For a price concern compare documented inclusions and exclusions. Keep each variant, supplier '
        'and language scope separate. Missing data is unknown. Do not make claims about competitors.')
    skills['pricing']['instructions']=(
        'Calculating a fare does not mean the guest asked for it. Check presentation_choice before ending the turn. For a price request show applicable figures with quote '
        'and reply. Explain which part of the trip is covered, distinguishing outside transport. Preserve headcount '
        'ranges, room choices and optional charges. A missing fare is an unpriced request, not a submitted enquiry. '
        'Give a relevant inclusion once and, if useful and permitted, offer a comparison the guest can share. '
        'When the guest is taking their next step, leave the breakdown to them.')
    skills['reengagement']['instructions']=(
        'Only for scheduled review. Compare the idea with the last replies and pictures. Wait if it repeats a topic, the guest is taking action or no new help is available. '
        'A chosen tour already supplies its length. When dates are flexible, help choose with one new highlight. '
        'Open directly with one new detail or unseen image tied to the guest’s interest. No new desk result accompanies a timer. Make it easy to react with one choice, '
        'keeping seasonal and other qualifications. A room option is not an assignment. For an undecided group, do not presume room occupancy or introduce a solo supplement. Check the itinerary. Leave unanswered questions, invitations, '
        'eligibility and pending work alone. A timer provides no new evidence. Respect stop requests.')
    return cfg
