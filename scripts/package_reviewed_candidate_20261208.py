"""Package reviewed source data; application code is delivered separately by Git."""
import hashlib
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from beta.config import digest


def bundle(base_catalog_id):
    folder=ROOT/'private/quality-review-20261208'
    source=ROOT/'private/business-html-20261206'
    ledger_raw=(folder/'review-ledger.json').read_bytes()
    ledger=json.loads(ledger_raw)
    graph=json.loads((folder/'catalog.json').read_text('utf8'))
    evidence=json.loads((source/'extracted.json').read_text('utf8'))
    issues=json.loads((source/'review-decisions.json').read_text('utf8'))
    objects=[('entities',id) for id in ['en-b8','beijing-5d','jiangnan-5d','tibet-service','tibet-service','tibet-service','tibet-service','tibet-hotel-5','3-s18-q44']]
    a10=next(d['id'] for d in ledger['decisions'] if d.get('image_index')==493)
    # Issue anchors show the reviewed object and source; no inference grants
    # booking, legal or health permissions.
    objects += [('materials',a10),('entities','1-s11-q13'),('entities','3-s18-q6'),('entities','jiangnan-5d')]
    ids={e['id'] for e in graph['entities']}
    objects=[(c,i if c!='entities' or i in ids else 'tibet-service') for c,i in objects]
    for issue,obj in zip(issues,objects,strict=True):
        issue['object']=list(obj)
        issue['resolution']=issue['resolution'].replace('保留源要求待业务审核','原要求留档；已按用户委托采用与2.0宪法一致的测试处理').replace('扩展介绍保留来源待审核','扩展介绍已按来源审核启用，不虚构缺图')
        issue['resolution']+=' 本轮由开发按用户委托完成Beta取舍，后续可修改；不是生产业务批准。'
    issues.extend([
        {'issue':'参考组合无单独售价被导入为禁止独立销售','resolution':'已纠正为未确认，不把资料缺失当禁止或授权出售。','object':['entities','2-s3-q9']},
        {'issue':'按州营销建议与具体团期的边界不一致','resolution':'原营销建议留档；分别读取实际假期、产品日期和交通信息，不直接判断整个州都不适合。','object':['entities','4-s5-holiday-2']},
    ])
    return {'source_label':'business-html-20261206','review_authority':'user-delegated-beta-review-20261208',
        'base_catalog_id':base_catalog_id,'base_catalog_digest':digest(ledger['before']),
        'catalog':graph,'configuration':json.loads((folder/'configuration.json').read_text('utf8')),
        'sources':evidence['sources'],'sections':evidence['sections'],
        'coverage':json.loads((source/'coverage.json').read_text('utf8')),
        'issues':issues,'decisions':ledger['decisions'],
        'review_ledger_sha256':hashlib.sha256(ledger_raw).hexdigest()}


if __name__=='__main__':
    path=ROOT/'private/quality-review-20261208/review-bundle.json'
    path.write_text(json.dumps(bundle(sys.argv[1]),ensure_ascii=False,indent=2),'utf8')
    print(json.dumps({'path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}))
