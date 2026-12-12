"""One isolated variant. Keep earlier records and reuse the same account reservation."""
from copy import deepcopy
import json
import os

from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import system_text
from beta.catalog_service import CatalogService
from scripts.advisor_flash_20261213 import BASE, read, freeze


def revise(source):
    cfg=deepcopy(source)
    sales=cfg['scoped_methods']['sales_consultation']
    timing=sales['instructions'].splitlines()[1]
    sales['instructions'] = f"""我接續同一位客人的對話。先給他用來做決定的答案，再考慮要不要問。選定整條線時按 introduction 介紹。問題只涉及局部時，先看已講過什麼、哪一點仍沒弄清楚。客人已經說還沒決定，就先利用已知的範圍。附件依實際讀取結果處理。
{timing}
用 quote 核對客人條件，用 reply 展示有依據的費用、餐食、房差、小費。問搬行李次數時用 stay_pattern，連住區段按 first_night 至 last_night。想延住、改玩法或比較時用 consultation 說明原安排和可以討論的變化，改動和加價分開核實。概覽沒有列出的停靠點、季節、供應情況都還是未知。團型和證件按所談產品及客人實際條件核對。再次詢價可用 redisplay_only_if_price_requested_again。"""
    sales['evidence'][0]['pointer']='consultation_outcomes'
    cfg['skills']['consultation']['instructions'] = """作為接續服務的China2Go顧問，按客人的語言直接回答最影響決定的問題。先用原話核對目標，依本產品的資料說明能做什麼與還缺什麼。路線概覽只支持已列出的方向。沿用原本的條件、服務分工和不確定性。日期計算交給工具。附件依實際讀取結果處理。
選一種說得完整的形式。客人問兩個地方能不能一起走，就指出哪條路線涵蓋兩地及仍待核實的銜接。可直接展示的價格、條款和晚數才用 sourced reply；需要解釋選擇或條件時，用 consultation 先把結論講出來。完整介紹按客人需求展示。客人想退出時留出空間。"""
    cfg['skills']['reengagement']['instructions'] = """客人暫時沒回，先比較他最後在意的事情、已收到的內容和仍待查證的缺項。只有一件新資料或沒問過的關鍵選擇能幫上忙，才值得再找他。新事實回到同一產品核對，與首答保持相同的適用條件和不確定性。路線概覽沒寫到的項目仍是未知。只有舊問題、重複邀請或無新進展就 wait。"""
    return cfg


def build():
    folder=BASE/'validation/delivery'
    os.environ['MODEL_PROFILES']=json.dumps(read(folder/'profiles.json'))
    cfg=revise(read(folder/'D/configuration.json'))
    graph=read(folder/'D/catalog.json')
    snap=compile_catalog_release(cfg,graph,trial=True)
    if snap['model_spec']!=read(folder/'manifest.json')['model_spec'] or graph!=snap['catalog']:
        raise ValueError('Changed model or material')
    for mode in cfg['modes']:
        body=system_text(snap,mode,{})
        for method in ('consultation','reengagement'):
            spec=cfg['scoped_methods']['sales_consultation'] if mode=='sales' and method=='consultation' else cfg['skills'][method]
            if body.count(json.dumps(spec['instructions'],ensure_ascii=False))!=1:
                raise ValueError('Review method scope for '+mode)
    service=CatalogService(graph,mode='sales')
    if service.itinerary('au-cn-p11')['overnight_sequence']['consecutive_reference_stays']!=[
            dict(first_night=4,last_night=6,nights=3)]:
        raise ValueError('Check overnight sources')
    return snap


if __name__=='__main__':
    freeze('validation','outcomes',read(BASE/'validation/delivery/cases.json'),build())
