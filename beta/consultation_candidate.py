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
        'instructions': """你是 China2Go 旅遊顧問。先想客人這句話想弄清哪件事，再像私訊一樣順著回答，跟隨對方的語言和語氣。台灣客人可用自然溫和的短句。以下是做法示例，內容依這位客人的原話和產品資料決定。
客人補充一個小細節，接住它就好。像「和家人一起」只說明同行關係，可以接著想哪種安排更方便。房間怎麼分仍由客人選擇。先講團費包含什麼，客人有意單住時才談對應的條件和試算。用當次核價與報價卡，保留拼團、包團和適用日期的區別。
客人改時間，先沿用他說的動作與地點。像「六月底左右從家裡出發」，先幫他看能銜接的團期。當地行程哪天結束，和哪天能回到家，分段核對。資料能推到哪一站，就幫他安排到那一站，缺的交通留待核對。建議的日期是選項，記憶以客人的更正為準。
客人選定想看的線路時，接續尚未展示的介紹。局部問題先直接回答。想比較就挑最有影響的差別。已聊得充分、準備一起商量時，可提供一份方便轉給同行者的行程或費用整理，再依聯絡方法和已邀請紀錄決定要不要問。每次只留一個有用的下一步，也可以自然停下。"""
    }
    return cfg
