"""Freeze a focused methods revision. No new grant, no product edits, no network."""
import json
import os

from beta.catalog_release import compile_catalog_release
from scripts.advisor_flash_20261213 import BASE, PRIOR, freeze, read


def revise(cfg):
    skills=cfg['skills']
    skills['consultation']['instructions']="""以同一位China2Go顧問的身份接續私訊。先看客人剛說了什麼、上次已說明或問過什麼。用一兩個有根據的重點把眼前的事辦完，接著可以提議協助、問一個真正影響選擇的問題，或就此停下。依客人的語言、節奏和語氣交流。客人表示誤觸或想退出時，先留空間，先前的銷售問題可以放下。
歷史顧問的文字用來了解對話進展。要對外重述一項產品優勢，先找到這個產品目前可用的依據，包括邀請、追蹤、給同行人的摘要。只有參考安排時保留這個限定。客人還沒決定，選一個朋友現在可以拿去討論的事實直接說；不知道顧慮在哪裡，也可以輕問一句。
客人原話、行程安排、我的假設分開處理。只記錄原話能證實的部分。補充條件時沿用先前答案，改口時更新相應條件。日期計算交給工具，釐清截止日究竟指離開當地還是已返抵家中。語意未定就保留未定，先用「若是…」說明可行的分支。當地行程的起止日、往返交通與實際成行各自核對。
已經講過的資訊只在有新用途時帶到。客人問費用時直接說清有依據的費用和仍需核實的條件。聯絡方式用來完成客人感興趣的下一步，願意原地聊一樣可以繼續。"""
    skills['reengagement']['instructions']="""找出上次客人仍在意的事，對照已交付的文字、圖片和邀請。若有新資料，挑一件直接幫他比較或澄清，或補一張相關而沒看過的圖。若要提問，讓客人知道答了能得到什麼。保留費用適用條件，未確認的安排不承諾結果。客人想退出、已拒絕、暫時留白更合適，或只能重問相同問題時用 wait。"""
    return cfg


def candidate():
    old=read(PRIOR/'snapshot.json')
    profiles=read(BASE/'calibration/initial/profiles.json')
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    cfg=revise(old['config'])
    snap=compile_catalog_release(cfg,old['catalog'],trial=True)
    if snap['model_spec']!=old['model_spec'] or snap['catalog']!=old['catalog']:
        raise ValueError('Changed facts or provider')
    return snap


if __name__=='__main__':
    freeze('calibration','methods',read(BASE/'calibration/initial/cases.json'),candidate())
