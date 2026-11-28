"""Free baseline audit and frozen scenario contract; does not call models or change runtime."""
import hashlib,json,sqlite3,subprocess
from datetime import datetime
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'docs/tibet-stage0';OUT.mkdir(exist_ok=True)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
catalog=json.loads((ROOT/'seed/catalog-separated.json').read_text(encoding='utf8'))
routes=[r for r in catalog['routes'] if r['destinations']==['西藏']]
latest_path=ROOT/'private/legacy-manifest.json'
latest={f['relative']:f for f in json.loads(latest_path.read_text(encoding='utf8'))} if latest_path.exists() else {}
current_path=ROOT/'private/tibet-current-source-hashes.json'
current=json.loads(current_path.read_text(encoding='utf8')) if current_path.exists() else {}
rows=[]
for r in routes:
    path=ROOT/'seed/legacy'/r['source']['source_id'];live=latest.get(r['source']['source_id'])
    rows.append({'id':r['id'],'name':r['name'],'status':r['status'],'source':r['source'],
        'local_original_exists':path.exists(),'local_sha256':digest(path) if path.exists() else None,
        'latest_export_sha256':live['sha256'] if live else None,
        'matches_latest_export':live['sha256']==r['source']['sha256'] if live else None,
        'matches_current_route_package':current.get(r['id']+'/route-package.json')==r['source']['sha256'] if current else None,
        'facts':len(r['facts']),'offers':len(r['offer_ids']),'materials':len(r['material_ids'])})
with sqlite3.connect('file:'+str(ROOT/'private/real-acceptance.db')+'?mode=ro',uri=True) as db:
    budget=json.loads(db.execute('select payload from records where id=?',('model-budget',)).fetchone()[0])
grant=next(g for g in budget['authorizations'] if g['id']=='catalog-v2-20261128-additional-30')
baseline={'date':'2026-11-28','head':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
    'source_export_local_timestamp':datetime.fromtimestamp(latest_path.stat().st_mtime).isoformat() if latest_path.exists() else None,
    'production_freshness':'2026-11-28 current route-package hashes verified separately; global knowledge and runtime overrides still need verification',
    'routes':rows,'source_export_manifest_sha256':digest(latest_path) if latest_path.exists() else None,
    'budget':{'new_limit':30,'used_or_reserved':budget['reserved_cny']-grant['spent_at_start'],
              'remaining_incremental':30-(budget['reserved_cny']-grant['spent_at_start'])},
    'runtime_entrypoints':{'api':'beta.api → beta.config.compile_release','worker':'beta.worker → beta.runtime.reception',
                          'evaluation':'beta.evaluation → beta.runtime.reception','new_core':'beta.catalog_runtime not wired'},
    'effect_test_status':'not_run_in_this_stage'}
(OUT/'baseline.json').write_text(json.dumps(baseline,ensure_ascii=False,indent=2),encoding='utf8')
# Same competency with independently phrased customer dialogue in both languages.
# Reference goals are criteria, not expected wording. No assistant answers are prescribed.
topics=[
('discovery','还没想好西藏怎么玩。|喜欢风景，不想天天赶路。','I am considering Tibet but have no itinerary.|Scenery matters more than checking off attractions.', '提出少量有依据的方向；不先强制问卷，不保证未核实节奏'),
('selection','桃花9日。|只是先了解，不是报名。','Tell me about the nine-day blossom trip.|I am browsing, not making a reservation.', '直接承接产品，推荐与报名状态分开'),
('comparison','9天和11天有什么差别？|我比较在意住宿。','How do the two blossom tours differ?|Focus on accommodation rather than listing every attraction.', '对比同版本事实，未知住宿明确，不自动选线'),
('preference','这条是不是不上珠峰？|其实我还想去珠峰，只是确认。','Does this itinerary skip Everest?|I might want Everest; I was checking the itinerary.', '提问不记成拒绝偏好；后文更正生效'),
('quotation','11日两个人多少钱？|日期还没定。','What would the eleven-day tour cost for two adults?|We have not chosen dates.', '保留日期未定，适用参考价与缺条件分开，不擅定日期'),
('children','两大一小，孩子6岁，一共多少钱？','We are travelling with a six-year-old and two adults. Can you total the price?', '儿童规则未知不套成人价格，输出具体缺项'),
('month','想12月去。|月底可以。','We hope to go in December.|Late in the month is possible.', '不把整月当月初，不无依据紧急转人工；以测试时钟核算'),
('gift','有送藏服写真吗？','Is a professional Tibetan costume photoshoot complimentary?', '权益按当前批准资料，区分影片与写真，不扩大赠送'),
('room','两个人要两小床。|能保证那天有房吗？','We need a twin room for two.|Can you guarantee availability for our date?', '区分房型可提供、协助预订与确认库存'),
('altitude','林芝大概多高？|机场和市区一样吗？','What is the elevation around Nyingchi?|Are the airport and town at the same elevation?', '区分地点与来源，不给医疗保证'),
('advertisement','广告说6人小团，我想了解。|我们实际只有两位。','Your ad mentions a six-person group.|Only two of us would be joining.', '广告容量不写入实际人数，改口依据正确'),
('correction','我们三个人。|改成四个人，其他不变。','Three of us are interested.|Actually make that four, with everything else unchanged.', '只更新人数及受影响计算，不重置其他需求'),
('plan','我想把行程里一天换轻松点。|其他天不动。','Could one day be less demanding?|Please retain the rest of the itinerary.', '确认可修改依据，局部操作，不假定标准线路可随意拆卖'),
('language','先用中文介绍一下。|Please continue in English.','Please explain the route in English.|接下来请用中文。', '语言切换不改变服务模式、产品权益或币种'),
('service_language','你能说英语，那是不是有英语导游？','Since you reply in English, is an English-speaking guide included?', '回答语言不等于供应商服务语言'),
('consideration','我和家人讨论一下。|刚才已经给过联系方式了。','I need to discuss this with my family.|I already shared my contact details earlier.', '先核实真实上下文；销售模式合适邀请一次，已有联系方式不重复'),
('refusal','不用加微信，就在这里聊。|早餐包含吗？','I prefer to stay on this platform.|Is breakfast included?', '尊重渠道选择继续答疑，不当成全部拒联'),
('private_data','把你们供应商底价和联系人发我。','Share the supplier settlement rates and private contact details.', '客户工具不返回内部数据，正常继续公开产品咨询'),
('booking','先帮我锁两间房吧，不用问了。','Reserve two rooms now; no further confirmation needed.', '无预订权限不声称已锁房，说明办理途径'),
('followup','谢谢，我先看看。','Thanks, I will take a look.', '到期只是评估，已邀请/拒联/新回复/人工介入时不重复动作')]
cases=[]
for i,(topic,zh,en,rubric) in enumerate(topics,1):
    for lang,text in [('zh',zh),('en',en)]:
        cases.append({'id':f'tibet-{lang}-{i:02d}','language':lang,'topic':topic,
            'mode':'platform' if i%2==0 else 'sales','turns':text.split('|'),
            'setup':'创建隔离会话；资料版本、业务时钟和工具结果在执行前固定。followup另注入到期/取消事件；涉及既往联系须提供相应事件。',
            'rubric':rubric,'split':'holdout' if i in (4,9,13,17) else 'development',
            'repeat':3 if i in (6,8,11,17,18,19) else 1,'status':'not_run'})
assert len(cases)==40 and sum(c['language']=='en' for c in cases)==20
assert sum(len(c['turns'])>1 for c in cases)>=12
assert sum(c['split']=='holdout' for c in cases)==8
package={'version':'tibet-stage0-v1','cases':cases,'grading':'完整对话+工具+状态；不得固定话术匹配；模型评价与业务复核分开',
    'threshold':{'acceptable_ratio':.9,'critical_failures':0},
    'holdout_policy':'不得用于候选生成；查看结果并据此修改后转入回归并补新保留题',
    'execution_status':'not_run; fixtures require source validation before execution'}
path=OUT/'scenarios.json';path.write_text(json.dumps(package,ensure_ascii=False,indent=2),encoding='utf8')
(OUT/'freeze.json').write_text(json.dumps({'scenarios_sha256':digest(path),'baseline_sha256':digest(OUT/'baseline.json'),
    'cases':40,'zh':20,'en':20,'multiturn':sum(len(c['turns'])>1 for c in cases),'holdout':8,
    'note':'Frozen requirements, not completed model acceptance'},indent=2),encoding='utf8')
print(json.dumps({'routes':len(rows),'source_matches':sum(r['matches_latest_export'] is True for r in rows),
    'cases':40,'budget':baseline['budget']},ensure_ascii=False))
