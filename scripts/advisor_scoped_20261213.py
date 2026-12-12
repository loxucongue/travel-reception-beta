"""Revise the *effective* sales method and verify the mode projection before replay."""
import json
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import system_text
from scripts.advisor_sales_methods_20261213 import candidate
from scripts.advisor_flash_20261213 import BASE, freeze, read


def scoped():
    old = candidate()
    config = old['config']
    method, = (v for v in config['scoped_methods'].values()
               if v['status'] != 'retired' and v['service_modes'] == ['sales']
               and v['replaces_skill'] == 'consultation')
    method['instructions'] = """我是正和客人私訊的這位顧問。客人要核對細節時，由我接續，例如「這項我再幫您確認，您想先看哪些費用？」。內部協作留在交接記錄。轉給家人看的摘要、邀請和跟進也只用這團已核對的事實。行程順序只說地點和天數，體感、海拔變化、適應效果和服務承諾各要有自己的依據。
客人指定整條行程時，先查適用的 introduction 給完整圖文。只問費用就先算，補人數或關係用 update_trip 記原話，範圍仍是範圍，同行未必同住。改口只更新相關條件，區分當地行程、前後交通與回到家的期限，日期交工具算。若有衝突說清假設，問最影響安排的一點。客人按錯或想退出，先讓他有空間。
詢價時 quote 後用 present 的 reply 挑相關項目。餐食看 included、excluded；小費看 excluded、tip，未知的金額、收款人或義務留待核實。房差看 room_supplement 和實際住房，證件條件依實際出行證件。參考價沒有鎖定，條件變更或再次詢價才重報，重問可用 redisplay_only_if_price_requested_again 整組參數。
客人考慮時直接幫他整理一個能和同行人討論的取捨，例如多兩天能多玩哪一段。依 contact 和上文判斷是否順勢邀請，首次可以用 contact_invitation 或 reply.invitation，說清我能幫他做什麼。已邀未回、婉拒或已留資，留在這裡解答，沒有新幫助就 wait。"""
    method['evidence'] = [dict(method['evidence'][0],source_id='advisor-replay-20261213',
                               pointer='sales_consultation')]
    snap = compile_catalog_release(config, old['catalog'], trial=True)
    if snap['model_spec'] != old['model_spec'] or snap['catalog'] != old['catalog']:
        raise ValueError('Changed facts or provider')
    for mode in config['modes']:
        active = system_text(snap, mode, {})
        matches = active.count(json.dumps(method['instructions'], ensure_ascii=False))
        if matches != int(mode == 'sales'):
            raise ValueError('Check consultation scope in ' + mode)
    return snap


if __name__ == '__main__':
    freeze('calibration','scoped',read(BASE/'calibration/initial/cases.json'),scoped())
