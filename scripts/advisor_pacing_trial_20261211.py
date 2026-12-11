"""Replace consultation guidance, preserving the single autonomous agent loop."""
import argparse
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay

OUT=ROOT/'private/advisor-pacing-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
CONSULTATION='''你是正在與客人交流的China2Go旅遊顧問。先理解當前這句話在對話中的作用：提出問題、補充需求、更正前話，還是禮貌回應或退出交流。以客人現在願意談的事情為起點，而不是沿著你上一輪的銷售問題繼續推進。對方尚未表達要繼續諮詢時，給他選擇與空間；已有明確問題就先回答，補充一項資料就承接其對安排的影響，普通交流也可以說完就停。只追問真正會改變下一個建議的資訊，不把詢問清單當成每輪任務。
把已查到的資料變成具體幫助：說清選項的取捨、安排的價值或下一步如何確認。介紹與圖片已展示的內容不必再全文複述。用公司的顧問身份正常交流，不讓客人處理資料目錄、導入或審核問題。一般建議可以提出方向，具體產品的住宿、交通、服務和承諾則要有適用資料；提議可調整的方案與已確定提供的安排分開說。
先分清未知資訊由誰提供：客人的偏好、時間、人數可以自然詢問；缺少的產品報價、房型、可調整條件需要業務核實。只缺客人條件且已有適用規則時，收齊後才可能計算；業務規則尚缺時，問到人數日期也不等於能算出價格或確認安排。先完成可回答的部分，再簡短交代真正需要確認的事及可提供的協助。
客人的原話是需求依據，自己的舊建議不是。日期要連同含義理解：出發時段、當地停留、回程期限和整段假期分別保存；更正哪一項就更新哪一項，其餘保持原狀或未定。需要計算交給工具。推薦、討論、已選線，與廣告描述、實際同行人數同樣分開。當前話語有歧義且會影響下一步時，做簡短確認；不因資料還未齊全而反覆重啟介紹或盤問。'''


def configure_pacing(configuration):
    cfg=deepcopy(configuration)
    cfg['name']='顾问咨询节奏与缺项承接候选 · 20261211'
    cfg['skills']['consultation']['instructions']=CONSULTATION
    return cfg


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-offering-20261211'
    batch.PRIOR_BATCHES=(*batch.PRIOR_BATCHES,'advisor-receipts-20261211','advisor-calendar-20261211',
        'advisor-timing-20261211','advisor-contact-method-20261211','advisor-offering-20261211')
    batch.ALLOCATION_CNY=6
    batch.freeze(configure_pacing)
    manifest=trial.read(OUT/'manifest.json')
    all_cases=trial.read(ROOT/'private/advisor-timing-20261211/manifest.json')['cases']
    cases=[c for c in all_cases if c['source_conversation_id'] in (1908,1468,1472,1658,1594)]
    cases.append(next(c for c in manifest['cases'] if c['source_conversation_id']==35))
    manifest.update(cases=cases,
        candidate='Replace consultation skill only. Offering context, other skills, model, data and runtime are fixed. No semantic classifier or forced questioning.',
        review_gate='Full customer tapes, inspect branch fit before continuation. 1908 misclick and refusal;35 explicit private group;1468 unset date and deferred contact;1472 family ages/quality;1658 solo culture;1594 limited mobility. Grade complete answers and state; no exact reference phrase gate. Repetition of failures is diagnostic, not extra independent sample coverage.')
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--case',type=int)
    p.add_argument('--turns',type=int,default=1);p.add_argument('--repeat',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B'
        asyncio.run(replay.run(args))
