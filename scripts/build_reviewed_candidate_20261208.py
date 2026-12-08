"""Build an isolated, reproducible candidate after delegated visual/source review.

The reviewed image indices refer to the immutable baseline hash below. Matching
is a migration operation; no such image/name rules are added to AI execution.
"""
import copy
import hashlib
import json
import re
import sys
from pathlib import Path
import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.catalog import Catalog, CatalogFact, Entity
from beta.catalog_release import ReceptionConfiguration, default_configuration
from scripts.reviewed_content_20261208 import FAQ, EXTENSIONS, RETIRED_METHODS

SOURCE = ROOT/'private/business-html-20261206'
OUT = ROOT/'private/quality-review-20261208'
BASELINE = '28486024dde59848bb34ce33f2a63465ac0b223545af60096174dca13d4afc79'


def save(name, value):
    (OUT/name).write_text(json.dumps(value, ensure_ascii=False, indent=2), 'utf8')


def build():
    raw = (SOURCE/'catalog.json').read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASELINE:
        raise ValueError('Reviewed baseline changed; rebase the decisions explicitly')
    graph = json.loads(raw)
    before = copy.deepcopy(graph)
    cfg = json.loads((SOURCE/'configuration.json').read_text('utf8'))
    intake = json.loads((SOURCE/'extracted.json').read_text('utf8'))
    rows = json.loads((OUT/'material-evidence.json').read_text('utf8'))
    entities = {e['id']: e for e in graph['entities']}
    decisions = []
    def public(id, text, key='reviewed_reference'):
        e = entities[id]
        for f in e['facts']:
            f['audience'] = 'internal'
        e['status'] = 'approved'
        e['summary'] = text
        e['facts'].append(CatalogFact(id=id+'-reviewed', key=key, value=text,
            audience='customer', status='approved', evidence=e['evidence']).model_dump(mode='json'))
    def retire(id, reason, replacement=None):
        entities[id]['status'] = 'retired'
        decisions.append({'id':id, 'result':'retired_source_retained', 'reason':reason,
                          'replacement':replacement})
    for id, text in FAQ.items():
        public(id, text)
    for n, (title, text, codes) in EXTENSIONS.items():
        id = f'3-s18-q{n}'
        public(id, '业务提供的延伸参考，具体承接与费用另核实。'+text)
        entities[id]['kind']='experience'
        entities[id]['names']['zh'] = title
        # A Tibet extension document is not evidence these places are in Tibet.
        entities[id]['destination_ids'] = (['beijing'] if n in (2,11) else
                                           ['jiangnan'] if n in (3,12) else [])
    for id, reason in RETIRED_METHODS.items():
        retire(id, reason)
    for n in range(24,40):
        dest = f'2-s3-q{n-19}' if n<=30 else f'1-s10-q{n-26}'
        source = entities[f'3-s18-q{n}']
        target = entities[dest]
        # Same supplied daily tables; preserve EN source evidence on the existing
        # combination rather than exposing a second conflicting product.
        target['evidence'].extend(source['evidence'])
        retire(source['id'], '中英文表为相同参考组合，使用已有逐日模块；原表留档。',dest)
    public('1-s8-q2', '业务花期参考：梅花2月下旬至3月中旬、玉兰3月、樱花3月中旬至4月上旬、桃花3月下旬至4月中旬，荷花约6月下旬至8月。西湖周边可按兴趣讨论，具体花况与开放受天气影响，不保证日期。')
    public('1-s8-q3', '春节、五一、十一等长假可能较拥挤。可以讨论避开高峰或调整顺序，不保证没有人潮。')
    holiday=entities['4-s5-holiday-2']
    # A photo inspiration card inherited the English product's draft outline.
    # Retain that source but separate it from the AU Chinese poster product.
    peach=entities['3-s20-q25']
    for f in peach['facts']:
        f['audience']='internal'
    peach['facts'].extend([
        CatalogFact(id='peach-review-scene',key='reviewed_reference',
            value='林芝桃花参考景观：嘎拉桃花村、嘎朗湖、嘎朗王宫。花期通常参考3月下旬至4月上旬，实际花况受天气影响。图片可作兴趣启发，不证明酒店已订、假期足够或保证看到盛花。',
            audience='customer',status='approved',evidence=peach['evidence']).model_dump(mode='json'),
        CatalogFact(id='peach-review-scope',key='product_scope',
            value={'english_private':['en-p11','en-p9'],'au_chinese':['au-cn-p11','au-cn-p9'],
                   'meaning':'同一景观适用于不同服务产品。原文9日方案待核实仅描述英文私人团；澳洲中文P9已有独立9日海报及逐日表。逐日安排与出发条件分别读取所选产品，照片不替代产品行程。'},
            audience='customer',status='approved',evidence=peach['evidence']).model_dump(mode='json')])
    decisions.append({'id':peach['id'],'result':'product_scope_corrected',
        'reason':'景观卡的英文私人团9日待确认说明不能覆盖已有完整海报的澳洲中文9日；拆开景观、产品关系和原营销话术。'})
    for f in holiday['facts']:
        if f['key']=='suggested_products':
            f['audience']='internal'
    holiday['facts'].append(CatalogFact(id='4-s5-holiday-2-reviewed',key='planning_scope',
        value='学校假期表仅作业务参考，客户实际放假时间仍需确认。桃花产品的日期及星期条件读取各产品的departure_reference；将假期、当地行程和往返交通分别核对。原文按州推荐是营销建议，不代表某州客户一定来不及，也不能推定客户有孩子或固定工作日。花期与团期不是同一概念，具体花况未提供。',
        audience='customer',status='approved',evidence=holiday['evidence']).model_dump(mode='json'))
    decisions.append({'id':holiday['id'],'result':'conflicting_advice_reconciled',
        'reason':'保留原始按州营销建议供追溯，产品日期以同源逐产品参考表为准；不以州别推导可行或不可行。'})
    for e in graph['entities']:
        if any(f['key']=='business_calendar_reference' for f in e['facts']):
            for f in e['facts']:
                if f['key']=='suggested_products':f['audience']='internal'
            if e['id']!=holiday['id']:
                decisions.append({'id':e['id'],'result':'calendar_fact_separated',
                    'reason':'保留假期表；原按州推荐及盛花/尾声判断作为内部营销参考，不当成已确认花况、可用产品或假期适配结论。'})
    public('3-s18-q44', '英文私人团车辆按人数和实际派车核实；2～6人及7人以上有不同参考车型。7人以上请顾问核对合适车辆。照片仅示意，不保证年份、座位布局或当日车型。', 'vehicle')
    public('3-s18-q45', '合同资料中的订金、取消口径见同源条款；证件、职业、年龄与健康承接需按实际情况核实。绒布不能安排时可由顾问核对帐篷或山脚酒店替代及退差条件；本目录没有确认库存。外宾团未默认赠送下午茶等中文团赠品。保险和车辆规格按实际合同与派车核实。', 'contract_scope')
    for id in ('2-s3-q15','1-s10-q17'):
        public(id, '业务提供的官方WhatsApp为 +86 159 9185 3693（https://wa.me/8615991853693）。业务说明出发前建立含顾问、导游和司机的服务群；此处提供联系信息不代表已经联系或建群。','support')
    for e in graph['entities']:
        if e['status'] in ('imported','conflict'):
            raise ValueError('Missing explicit knowledge review: '+e['id'])
    # Visual review covered sheets 00..21 (all 505 baseline images). Canonical
    # candidates must also have very close pixels and the same aspect ratio.
    arrays=[]
    for r in rows:
        with Image.open(ROOT/r['blob_path']) as im:
            arrays.append(np.asarray(im.convert('RGB').resize((32,32)),dtype=np.float32))
    parent=list(range(len(rows)))
    def root(i):
        while parent[i]!=i:
            parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i in range(len(rows)):
        for j in range(i):
            a,b=rows[i]['dimensions'],rows[j]['dimensions']
            if abs((a[0]/a[1])/(b[0]/b[1])-1)>.025:continue
            if float(np.mean(np.abs(arrays[i]-arrays[j])))<=4:
                parent[root(i)]=root(j)
    groups={}
    for i in range(len(rows)):groups.setdefault(root(i),[]).append(i)
    canonical={}
    for members in groups.values():
        best=max(members,key=lambda i:(rows[i]['dimensions'][0]*rows[i]['dimensions'][1],rows[i]['status']=='approved'))
        for i in members:canonical[i]=best
    mats=graph['materials']; bymid={m['id']:m for m in mats}
    group_text={g['id']:g['text'] for s in intake['sections'] for g in s.get('groups',[])}
    group_labels={g['id']:str(g['tables'][0][0][1]) for s in intake['sections']
                  if s['id'] in ('1-s11','2-s4','3-s20') for g in s['groups'] if g.get('tables')}
    def codes(i):
        return list(dict.fromkeys(s['asset_code'] for s in rows[i]['sources'] if s.get('asset_code')))
    def contains(text, code):
        return bool(re.search(r'(?<![A-Za-z0-9])'+re.escape(code)+r'(?![A-Za-z0-9])',text))
    def attach(i, eid):
        m=mats[canonical[i]]; e=entities[eid]
        if eid not in m['entity_ids']:m['entity_ids'].append(eid)
        if m['id'] not in e['material_ids']:e['material_ids'].append(m['id'])
    # Restore explicit document associations and propagate all old links to the
    # chosen original, including receipts' introduction references.
    replacements={mats[i]['id']:mats[canonical[i]]['id'] for i in range(len(rows))}
    for i,m in enumerate(mats):
        for eid in list(m['entity_ids']):attach(i,eid)
        for code in codes(i):
            for eid,label in group_labels.items():
                if contains(label,code):attach(i,eid)
            for n,(_,_,refs) in EXTENSIONS.items():
                if code in refs.split():attach(i,f'3-s18-q{n}')
            for eid,txt in group_text.items():
                if eid in entities and entities[eid]['kind']=='module' and contains(txt,code):attach(i,eid)
    # These reviewed photographs are reference facilities or seasons, not a
    # guaranteed room allocation, health outcome, weather, or included activity.
    special={268:('tibet','桃花与古堡景观参考；具体地点以图文安排核实'),
        271:('en-w8','冬季湖泊与野生动物景观参考'),272:('tibet','布达拉宫秋色参考'),
        273:('tibet','冬季寺院雪景参考'),274:('tibet-hotel-16','日喀则希尔顿建筑参考'),
        275:('tibet-service','供氧设备显示面板参考；非供氧效果或所有酒店配置证明'),
        276:('3-s18-q44','车辆座舱参考'),279:('en-w8','冬季水岸动物景观参考'),
        280:('tibet-service','石锅餐食示意，是否包含按对应产品'),
        308:('tibet-service','酒店客房示意，具体酒店房型需核实'),
        310:('tibet-service','酒店双床客房示意，非库存承诺'),
        311:('3-s18-q44','车载氧气设施参考，非医疗效果保证'),
        312:('3-s18-q44','车辆外观参考'),313:('3-s18-q44','大团车辆座舱参考'),
        314:('3-s18-q44','大团车辆座椅参考'),320:('tibet','布达拉宫观景体验参考'),
        329:('tibet-service','客房示意，酒店身份与当日房型未由照片核实'),
        415:('jiangnan-seasons','江南水岸春花参考'),417:('jiangnan-seasons','玉兰春花参考'),
        418:('jiangnan-seasons','梅花景观参考'),419:('jiangnan-seasons','水乡绿意参考'),
        420:('jiangnan-seasons','西湖绿意参考，拍摄月份未核实'),424:('1-s11-q6','寒山寺建筑参考'),
        426:('jiangnan','茶点示意，不据此承诺免费赠送'),428:('jiangnan-seasons','水乡秋色参考'),
        432:('jiangnan-seasons','西湖桃花参考'),433:('jiangnan-seasons','山塘秋色参考'),
        434:('1-s11-q13','乌镇街巷参考'),436:('jiangnan-seasons','苏州园林秋色参考'),
        437:('jiangnan-seasons','西湖荷花参考'),439:('jiangnan-seasons','水岸樱花参考'),
        447:('jiangnan-seasons','西湖春季景观参考'),449:('jiangnan-seasons','西湖秋色参考'),
        451:('jiangnan-seasons','水乡季节景观参考'),455:('jiangnan-seasons','西湖冬季景观参考'),
        456:('jiangnan-seasons','水乡深秋景观参考'),
        281:('2-s4-q1','故宫建筑全景参考'),318:('tibet-service','藏式餐食示意，非所有产品包含'),
        375:('tibet-service','藏式茶点示意，非免费赠品承诺'),
        368:('3-s18-q3','上海老建筑参考；非深圳配图'),401:('3-s18-q13','成都寺院秋色参考')}
    for i,(eid,caption) in special.items():
        attach(i,eid);mats[canonical[i]]['caption']=caption
    # English-language posters are translations of AU Chinese products. A10's
    # documented day-order conflict remains disabled with a completed decision.
    for i,eid in {494:'au-cn-b8',495:'au-cn-l8',496:'au-cn-p11',497:'au-cn-p9',498:'au-cn-w8'}.items():
        attach(i,eid)
        mats[i]['caption']=entities[eid]['names']['zh']+'的英文译图，仍为澳洲中文服务产品，不是英文私人团。逐日主线已对照简体原图；译图有简写，遗漏不表示取消景点，住宿为参考。'
    disabled={493:'A10英文海报与简体D4/D5冲突；采用简体日程，保留原英文图不展示。'}
    for i,m in enumerate(mats):
        if i in disabled:
            m['status']='retired';reason=disabled[i]
        elif canonical[i]!=i:
            m['status']='retired';reason='已视觉核对的同画面缩略图/重复编码，关联转移到较清晰原图。'
        elif m['entity_ids']:
            m['status']='approved';reason='原图视觉内容与HTML明确关联或上列人工图像说明一致；按参考用途启用。'
            if i not in special and i not in range(494,499):
                labels=[entities[eid]['names'].get('zh','') for eid in m['entity_ids'] if entities[eid]['kind'] not in ('route','destination')]
                if labels:m['caption']='；'.join(dict.fromkeys(labels))[:180]+'：业务参考图片，具体安排以所选产品为准。'
        else:
            m['status']='retired';reason='已查看图像，但缺少足以建立准确产品关系的证据，留档不用作确定配图。'
        decisions.append({'id':m['id'],'image_index':i,'result':m['status'],'reason':reason,
                          'canonical_id':replacements[m['id']], 'entity_ids':m['entity_ids']})
    for e in graph['entities']:
        e['material_ids']=list(dict.fromkeys(replacements[x] for x in e['material_ids'] if bymid[replacements[x]]['status']=='approved'))
    for m in mats:
        m['entity_ids']=[eid for eid in m['entity_ids'] if m['id'] in entities[eid]['material_ids']]
    for intro in graph['introductions']:
        for item in intro['items']:
            if item['kind']=='material':item['reference_id']=replacements[item['reference_id']]
    for old in before['entities']:
        if old['status'] in ('imported','conflict') and not any(d['id']==old['id'] for d in decisions):
            decisions.append({'id':old['id'],'result':'approved_curated','reason':'逐条提炼为有来源的事实与适用条件；原文指令、绝对承诺留在内部来源。'})
    for e in graph['entities']:
        if e['kind']=='module' and e['module_ids'] and e['independent_sale']=='not_allowed':
            # Earlier extraction inferred a prohibition from an absent tariff.
            # These source tables are suggestions; neither sale permission nor
            # a sale prohibition was supplied by the business.
            e['independent_sale']='unknown'
            decisions.append({'id':e['id'],'result':'condition_corrected',
                'reason':'参考组合缺少单独售价不等于业务禁止销售；独立销售改为未确认，不建立报价或预订权限。'})
    # The release consumes revised base skills, not another stacked global patch.
    base=default_configuration(cfg['catalog_id'])
    cfg['modes']['sales']['goal']=base['modes']['sales']['goal']
    cfg['modes']['au_chinese']['goal']=base['modes']['sales']['goal']+' Prefer simplified Chinese initially, adapt to the guest. Market is context, never proof of nationality or passport. Chinese shared tours and English private tours are different products.'
    cfg['skills']['consultation']=base['skills']['consultation']
    cfg['skills']['contact']=base['skills']['contact']
    cfg['skills']['planning']=base['skills']['planning']
    cfg['skills']['planning']['activate_on'].append({'tool':'calculate_dates','arguments':{}})
    cfg['skills']['discovery']=base['skills']['discovery']
    cfg['scoped_methods'].pop('new_business_advice',None)
    # Existing bounded final-response capability: no extra tools, no additional
    # time or spending allowance. A limited completion stays labelled as such.
    cfg['policy']['budget_closing_response']=True
    cfg['name']='业务资料委托审核与回答质量候选 · 2026-12-08'
    result=Catalog.model_validate(graph).model_dump(mode='json')
    ReceptionConfiguration.model_validate(cfg)
    save('catalog.json',result);save('configuration.json',cfg)
    save('review-ledger.json',{'authority':'2026-12-08用户明确委托全部审核，限独立Beta测试',
        'source_sha256':BASELINE,'visual_sheets_seen':list(range(22)),'decisions':decisions,
        'before':before, 'production_approval':False})
    counts={'entities':len(result['entities']),'approved_entities':sum(e['status']=='approved' for e in result['entities']),
        'materials':len(mats),'approved_materials':sum(m['status']=='approved' for m in mats),
        'reviewed_pending_knowledge':sum(e['status']=='imported' for e in before['entities']),
        'reviewed_pending_materials':sum(m['status']=='imported' for m in before['materials']),
        'unreviewed':sum(x['status'] in ('imported','conflict') for x in [*result['entities'],*mats]),
        'unlinked_originals':[i for i,m in enumerate(mats) if canonical[i]==i and not m['entity_ids'] and i not in disabled]}
    save('counts.json',counts);print(json.dumps(counts,ensure_ascii=False))
    return result,cfg


if __name__=='__main__':build()
