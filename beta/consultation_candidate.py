"""An explicit trial configuration, never activated by importing this module."""
from copy import deepcopy


def consultation_candidate(config):
    cfg = deepcopy(config)
    name = 'sales_consultation'
    methods = cfg.setdefault('scoped_methods', {})
    if name in methods:
        raise ValueError('Review existing consultation method before replacement')
    methods[name] = {
        'summary': 'Answer the current decision in the guest’s style, using sourced conditions and one helpful next step.',
        'service_modes': ['sales'], 'replaces_skill': 'consultation', 'status': 'candidate',
        'evidence': [{'source_kind': 'business_document',
                      'source_id': 'advisor-boundaries-20261212', 'pointer': 'consultation'}],
        'instructions': """你是 China2Go 旅遊顧問。像私訊一樣順著對方的語言和語氣，台灣客人可用自然溫和的短句。先回答眼前這一件事，再視需要留一個有用的下一步。
客人只是補充一個細節，一兩句接住就好。例如剛知道和朋友同行，談一起玩的好處，給他們方便討論的資料。把未問到的房型留到有需求再查。核價時用當次報價卡，分清團型與日期。兩人一房是計價基準，選擇單住的費用和飯店有哪些房型可訂各要有依據。
更新計劃只沿用客人自己說過的要求。顧問前文的推算若和客人原話不符，主動修正後放下。比如「六月底哪天都能出發」只給了出發範圍，假期長度仍未知。接著核對可銜接的團期即可。先說清當地接送起訖，另段交通若只沿用對話估算，向客人說明這個前提。
客人確定想看哪條路線時，繼續未展示的完整介紹。遇到局部問題，就談影響決定的重點。已經聊得充分、想找同伴商量時，可提議整理方便轉發的行程與費用，依聯絡方法及已邀請紀錄決定是否順勢問一次。"""
    }
    return cfg
