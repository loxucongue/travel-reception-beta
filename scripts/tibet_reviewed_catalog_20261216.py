"""Data corrections from the recorded review. Build locally without replay or activation."""
from copy import deepcopy
import hashlib
import json

from beta.catalog_release import compile_catalog_release
from scripts.tibet_advisor_20261216 import ROOT, OUT, build, proof
from scripts.tibet_fare_review_20261216 import _fact
from pathlib import Path

# Same checked inputs, recompiled under the current execution protocol.
PARENT = 'e8042579e66a0b74d35babbb666b5ba8fda98fc281b5ad73561ad56d5f14038a'
JIANGNAN = 'a55c2f534eafe9ee549cf84efaa67ad6d0743d4ab6068576a39206c1ec89b734'


def reviewed(parent, document):
    if parent['digest'] != PARENT or hashlib.sha256(document.read_bytes()).hexdigest() != JIANGNAN:
        raise ValueError('Review the changed rehearsal or supplier file first')
    data = deepcopy(parent['catalog'])
    routes = {e['id']: e for e in data['entities'] if e['kind']=='route'}

    def evidence(route, field):
        row, = [f for f in routes[route]['facts'] if f['key']==field
                and f['audience']=='customer' and f['status']=='approved']
        return row['evidence']

    def add(route, key, value, refs):
        detail = _fact(route, key, value, [*refs,proof(Path(__file__),route+'/'+key)])
        routes[route]['facts'].append(detail)

    add('jiangnan-5d','service_scope',
        '一位也能出發，單人團費和車輛座位數要另核。用車按人數安排，2～3位配5座、4～5位配7座、6～7位配9座，車型不能指定。8位以上也需另核。停留可討論，仍須配合車程、停車條件與預約。',
        [dict(source_kind='business_document',source_id='business-html-20261206/1.txt',
              pointer='L124, L171, L310, L835, L1305',sha256=JIANGNAN)])
    # This limits a service claim even when the day-by-day plan is not loaded.
    add('au-cn-p11','service_scope',
        '林芝進、拉薩出。參考住宿第7與第9晚都在日喀則，中間第8晚住絨布。這段有往返。行程未提供全程各晚海拔、無障礙評估或個人適行結論。',
        evidence('au-cn-p11','route_outline'))
    add('au-cn-w8','service_scope',
        '拼團有最低人數條件，實際日期、成團與空位均待確認。冬遊尚無逐日團期和可直接使用的價格表，多人同行也須核實。',
        evidence('au-cn-w8','group_terms')+evidence('au-cn-w8','price_status'))
    add('au-cn-l8','service_scope',
        '可比較團費包含的服務，沒有各項成本分攤明細。團型標示的人數是容量，同一批旅客實際報名人數另計。',
        evidence('au-cn-l8','included')+evidence('au-cn-l8','group_terms'))
    revised=compile_catalog_release(parent['config'],data,trial=True)
    for key in ('config','model_spec','tool_contracts'):
        if revised[key]!=parent[key]:
            raise ValueError('Unexpected runtime change')
    return revised


def main():
    current=reviewed(build(),ROOT/'private/business-html-20261206/1.txt')
    OUT.mkdir(parents=True,exist_ok=True)
    target = OUT / 'reviewed-candidate.json'
    if target.exists() and json.loads(target.read_text('utf8'))!=current:
        raise ValueError('Keep the frozen data review intact. Use a separate candidate folder.')
    target.write_text(json.dumps(current,ensure_ascii=False),encoding='utf8')
    print(current['digest'])


if __name__=='__main__':
    main()
