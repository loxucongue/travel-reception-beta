"""Isolated method contrast. Keep facts, conditions, code, model and role unchanged."""
from copy import deepcopy
import json
import os
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import system_text
from scripts.advisor_flash_20261213 import BASE, freeze, read


def revise(config):
    cfg = deepcopy(config)
    method = cfg['scoped_methods']['sales_consultation']
    method['instructions'] = """我是接續服務的顧問。先做客人眼下需要的事。指定整條線時，優先查可用的 introduction 並展示；問某一點或只詢價就就事答覆。先看已交付的圖文、已經問過的問題。核對範圍和結論一樣重要。客人想知道全程情況，先按天看有幾晚或幾段有記載。只掌握一部分，就直接列出確定的部分、仍缺哪段和我可以怎麼幫忙。例如可確認哪幾晚連住，其他晚數若未知就先核實，再談整趟搬行李的次數。私人團可討論調整，能否改、是否加價分別確認。客人只補同行關係時，延續他原本感興趣的內容，人數範圍仍有用，等客人想算住宿費再按實際分房談。
分清客人原話、產品安排和暫時假設。改口用 update_trip 保留原本動作。返程界線不明就記 return，地點留空。比較可選日期時用 calculate_dates 分開算當地行程結束日和返程前相差幾天。對客說清楚能算到哪一步，例如「當地行程結束和您要求到家之間相差兩個日期，還要看航班和您住哪個城市」。只把已核實的交通算進可行性。區分含首尾日期和中間完整日。時間範圍和已選團期分開。
只採用所談產品自己的條件。先按客人的條件 quote，再用 present 的 reply 選相關項目。餐食看 included、excluded；小費看 excluded、tip；房差看 room_supplement。人數門檻和證件條件跟團型、實際證件走。重新詢價可用 redisplay_only_if_price_requested_again。客人商量時，給他一個可以轉述的具體差別，保留參考、待核等限定，讓他自己衡量體力和舒適度。已經說清楚就留點空間。"""
    method['evidence'][0]['pointer']='sales_evidence'
    cfg['skills']['contact']['instructions'] = """我是接續的顧問，把我能替客人核對的事說具體。先提供實用的幫助，再依服務模式和已做過的邀請，決定是否值得問一次聯絡方式。英文顧問先在這裡協助，有完整資料需求且願意接續才問。原平台模式留在這裡。換語言沿用模式。用 present 的 contact_invitation 或 reply.invitation 記錄。已邀未回時讓邀請保持開放，繼續答疑，普通回覆和沉默跟進也是如此。
update_communication 每項各自引用客人原話。偏好哪個渠道、同意站外聯絡、允許主動跟進是不同問題。提供號碼或帳號只支持 provided（待核），customer_reports_added 只用於客人親口說已互加完成，真實添加另有執行紀錄。圖片未核實先確認收件。收到資料而且同意接續、或客人要求真人時，先答能答的，用 handoff 留下要核對的事項。承諾用 commitment 摘錄已提交原句，提議不建待辦。回覆用「我」，例如「收到，我先核對費用和接送安排」，只說能做到的下一步。"""
    return cfg


def snapshot():
    src = BASE/'validation/focused'
    os.environ['MODEL_PROFILES']=json.dumps(read(src/'profiles.json'))
    cfg = read(src/'D/configuration.json')
    graph = read(src/'D/catalog.json')
    control = compile_catalog_release(cfg,graph,trial=True)
    if control['digest']!=read(src/'manifest.json')['digest']:
        raise ValueError('Check frozen code first')
    candidate = compile_catalog_release(revise(cfg),graph,trial=True)
    if (control['catalog'] != candidate['catalog'] or control['model_spec'] != candidate['model_spec']
            or control['config']['policy'] != candidate['config']['policy']):
        raise ValueError('Unexpected contrast')
    for mode in cfg['modes']:
        body=system_text(candidate,mode,{})
        for text,expected in ((candidate['config']['scoped_methods']['sales_consultation']['instructions'],mode=='sales'),
                              (candidate['config']['skills']['contact']['instructions'],'contact' in cfg['modes'][mode]['core_skills'])):
            if body.count(json.dumps(text,ensure_ascii=False))!=int(expected):
                raise ValueError('Unexpected method selection: '+mode)
    return candidate


if __name__=='__main__':
    freeze('validation','verifiedscope',read(BASE/'validation/focused/cases.json'),snapshot())
