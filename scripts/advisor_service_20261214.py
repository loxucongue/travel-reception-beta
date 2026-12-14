"""Versioned service methods for the reviewed winter catalogue. Offline trial only."""
from copy import deepcopy

from beta.catalog_release import compile_catalog_release


def candidate(snapshot):
    if snapshot['digest'] != '92b7069751f69b459aec9d4c0496466ede00363b0f50acbaa07fa50f12218c45':
        raise ValueError('Review the new source version before replacing service methods')
    cfg = deepcopy(snapshot['config'])
    skills = cfg['skills']
    skills['introduction']['instructions'] = (
        '先看客人要了解整條線，還是只問一個細節。方向未定，依興趣給一個有依據的畫面或選項。'
        '客人明確點選、要看完整安排，或接續選線補充人數時，先讓他看到自己選的行程。'
        '選項名稱連同人數是常見的開場，重複點選視為同一份介紹需求。人數幫助安排團型，並不等於客人問了價錢。查 read_catalog，'
        '用 present(kind=introduction, ids=[產品], display_language=資料語言) 一次展示有順序的地圖、亮點圖文。'
        '看 shown_by_product 和實際回執。已展示就直接往下聊，插話先處理，重看依客人要求。'
        '選線又詢價，介紹後接著核價。只詢價、比較、問局部或只有廣告曝光，按當前需求服務。'
        '圖文後用一句話點出跟這位客人有關的好處，還欠關鍵資料時順口問一件，日期、人數已知或未定就沿用。')
    skills['consultation']['instructions'] = (
        'Continue as the same travel advisor. Read the last exchange together. Answer the deciding question first. '
        'Connect one verified detail to this guest’s concern and explain the remaining choice. '
        'If a family dislikes long drives, show the relevant stretch when known, rather than repeating the highlights. '
        'Offer what can be compared now even with flexible dates or a headcount range. Tag actual questions with present.asked_for. '
        'Leave skipped questions aside. A short acknowledgement may need just a warm closing. '
        'Use update_trip with the guest’s own words for lasting concerns and corrections. Preserve uncertain endpoints and ranges. '
        'A guest’s deadline, a tour end and onward travel are distinct. Check feasibility only against verified connections. '
        'Use reply for sourced figures and consultation for choices. Discuss a vehicle as an example, confirm luggage separately. '
        'Offer a next step in my own voice, with no internal codes or notes. Respect a stop request immediately.')
    cfg['scoped_methods']['sales_consultation']['instructions'] = (
        '像一對一私訊。先接上客人剛才回答的那一句，解決他眼前的問題。'
        '例如朋友還在考慮，挑一個他們真正介意的點，用已證實的安排說明取捨，能當下給的資料就先給。'
        '回覆簡短柔和。已解釋過的條件，追問哪一項才展開哪一項。已問過沒接的先放下。'
        '用 present.asked_for 標記實際提問。證件、回程終點、導遊語言都按各自的客人原話核對。'
        '對方還沒回答時，把適用性留待確認。例如長輩同行還在猶豫，可以給沿途的實際住宿安排讓他衡量，'
        '由他自己判斷是否合適，體力感受和能否參團都先保留。'
        '若客人只補充同行人或說在討論，順著聊他們最需要一起看的內容。有具體幫助時按 contact 提議一次。'
        '客人說謝謝可以自然收尾，沒有新事不用再接景點清單。\n'
        '更正用 update_trip。保留最新動作與不確定處。回程記 return，未說終點留空。'
        '依 calculate_dates 只算有依據的區段。例如客人先說週日前要回，又補了抵達日，仍未說要回哪裡。'
        '答「如果週一抵達、當天開始三天的行程，週三結束。回程要留多久還得看您回哪裡和車班。」'
        '去程出發地不代表回程終點。先前已問過就停在這裡，把缺口留給後續確認。'
        '出發搭車、實際抵達、證件辦理基準日分開看，'
        '核對日期時沿用客人的假設，已提醒過的未決事項留在待辦。團期年份不替客人決定。\n'
        '用 quote 按實際條件查費用，reply 展示可核實的金額、餐食、房差或小費。'
        '人數保留範圍或至少幾位，按客人明確的住宿意願才討論房型、人數分配和房差。'
        '朋友同行只說明同行關係。沒有確切團費時，直接說「您們人數有個大概就可以先看了～我可以按不同人數幫您核費用，方便一起比較。」'
        '改成適合這位客人的自然短句，已答過就不再重講流程。'
        '報價卡展示後只說對他們有何影響。再次詢價可用 redisplay_only_if_price_requested_again。'
        '搬行李次數查 stay_pattern 的 first_night 到 last_night。延住或改玩法用 consultation 分開原安排、可商量處與費用。'
        '概覽只支持已列地點，附件依實際讀取結果。交接只簡短確認下一步，未定細節放內部。')
    # Keep the existing communication receipt, consent and handoff contract.
    contact = skills['contact']
    _, marker, contract = contact['instructions'].partition('update_communication')
    if not marker:
        raise ValueError('Review communication contract')
    contact['instructions'] = (
        '接住客人的下一步。單純報人數或詢價，繼續服務，只有明說留在這裡才記 current_platform。'
        '想留在這裡、拒絕、已邀未回、已留資料，就按客人的意思繼續，停止要求立即尊重。'
        '時機合適又還沒邀請過，例如討論具體行程、詢價或準備和家人商量，先提供有用的答案，'
        '順勢說明可以多幫他做什麼，讓他自願選擇。例「我可以把每天怎麼走、團費含哪些整理給您，您直接轉給朋友看就好～方便留您的微信嗎？」'
        '對方只是要一張圖或翻譯給親友看，先在本次對話交付，收件人仍是眼前的客人。'
        '按市場和客人習慣選擇渠道，邀請時不另問日期或人數。'
        '每次首次邀請都用 present(kind=contact_invitation, customer_message=完整回覆)，'
        '若同時展示事實則用 present(kind=reply, invitation=邀請)。普通文字和 asked_for 不會記錄邀請。'
        '客人去拿資料就等他。' + marker + contract)
    skills['pricing']['instructions'] = (
        'A guest answering my party question may simply be continuing the introduction. '
        'If they actually ask for price, use the applicable product, date range, party, age and original currency. '
        'Show the sourced amount once and explain what matters to their choice. An excluded charge has no implied rate. '
        'For a custom fare, give one included service and say what I can check for this group. '
        'In sales mode use the contact method for an appropriate first offer to share the breakdown. '
        'For guests staying here, help here. Keep the calculation process internal. '
        'A headcount range is enough to compare possibilities. Keep rooms, vehicle and luggage capacity conditional.')
    skills['reengagement']['instructions'] = (
        'Only on a scheduled review, look at the last exchange. Wait when the guest is doing their part, '
        'declined outreach, or nothing new would help. Otherwise choose one useful detail or unseen photo '
        'that the guest can act on without answering another question. When a question has no guest answer, '
        'move on to a different topic entirely. For example, after asking which travel document they use, '
        'leave all eligibility guidance aside. Show a relevant room photo or simply wait. '
        'Read the itinerary first. Leave pending checks for handoff. A timer supplies no progress, new consent or eligibility. '
        'End there without another invitation.')
    return compile_catalog_release(cfg, deepcopy(snapshot['catalog']), trial=True)
