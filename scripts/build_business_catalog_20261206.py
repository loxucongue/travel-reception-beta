"""Reviewed rehearsal projection of supplied pages, with lossless intake alongside.

Review decisions are versioned here, not keyword rules in the reception runtime.
Imported does not mean production-approved. No legacy product source is read.
"""
import json,re,sys,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from beta.catalog import Catalog
from beta.catalog_release import default_configuration,ReceptionConfiguration
from scripts.import_business_html_20261206 import OUT,save

VERSION='business-html-20261206-v1'

def build():
    intake=json.loads((OUT/'extracted.json').read_text(encoding='utf8'))
    sections={s['id']:s for s in intake['sections']};sources={s['id']:s for s in intake['sources']}
    graph={'schema_version':2,'entities':[],'prices':[],'materials':[],'financial_terms':[], 'rules':[],'introductions':[]}
    decisions=[];mapped={s:[] for s in sections};byid={}
    def evidence(pointer,quote=''):
        source=pointer.split('-')[0]
        return [{'source_id':sources[source]['name'],'pointer':pointer,'quote':quote,
                 'sha256':sources[source]['sha256'],'source_kind':'business_document'}]
    def entity(id,kind,name,pointer,dest=None,summary='',days=None):
        e={'id':id,'kind':kind,'names':{'zh':name},'summary':summary,'supplier_id':'china2go',
           'destination_ids':[dest] if dest else [],'facts':[],'evidence':evidence(pointer),
           'source_version':VERSION,'status':'approved','material_ids':[],'module_ids':[], 'experience_ids':[],'offer_ids':[]}
        if days:e['duration_days']={'state':'known','value':days,'evidence':evidence(pointer)}
        graph['entities'].append(e);byid[id]=e;mapped[pointer.split('-q')[0]].append(id)
        return e
    def fact(e,key,value,pointer,audience='customer',status='approved',modes=None):
        f={'id':e['id']+'-f'+str(len(e['facts'])+1),'key':key,'value':value,
           'evidence':evidence(pointer),'audience':audience,'status':status,
           'scope':{'service_modes':modes or []}}
        e['facts'].append(f);return f['id']
    for id,name,p in [('tibet','西藏 Tibet','3-s1'),('jiangnan','上海苏州杭州乌镇 Jiangnan Shanghai Suzhou Hangzhou Wuzhen','1-s1'),('beijing','北京 Beijing','2-s1')]:
        e=entity(id,'destination',name,p)
        rows=sections[p]['tables'][0]
        for row in rows:
            if len(row)==2 and row[0] in ('推薦方向','目的地'):fact(e,row[0],row[1],p)
    # Exact sources define distinct English/private and Chinese/shared products.
    groups=sections['3-s5']['groups']
    for g in groups[:9]:
        code=g['title'].split('・')[0];days=int(re.search(r'\d+',code).group())
        e=entity('en-'+code.lower(),'route',g['title'].split('（')[0],g['id'],'tibet',g['answers'][0] if g['answers'] else g['text'],days)
        e['aliases']=[code];fact(e,'route_outline',g['answers'][0],g['id'])
        if code=='E10':
            # Preserve marketing original in intake, project the evidenced stops
            # without turning a claimed gentle adjustment into a health outcome.
            e['summary']='10 days: Nyingchi → Basum Tso → Lhasa → Yamdrok Lake → Everest Base Camp → Shigatse → Namtso. Starts in Nyingchi; exact daily allocation is not supplied.'
            e['facts'][0]['value']=e['summary']
        fact(e,'service','英文外宾产品：私人包团，2位起；英文或双语导游。报价按日期、人数、住宿及导游要求由顾问核实，本目录没有可套用的固定报价。产品系列不会因为客户改说中文而改变。','3-s5')
        fact(e,'hotels','拉萨参考可接待外宾的四星供氧酒店；含珠峰的线路参考绒布旅馆。升级品牌酒店另行核价。具体酒店未预订，冬季绒布营业和替代住宿须确认。','3-s5')
        fact(e,'itinerary_precision','这是有来源的路线概要，不是完整逐日行程。缺少具体哪天安排时，只给明确标示的参考方案，不把景点顺序推测成已确定日程。','3-s5')
    # Source includes one full eight-day example; keep it attached to that product.
    b8days=['抵达拉萨，接机休息适应','布达拉宫、大昭寺、八廓街、藏香制作','羊卓雍措、卡若拉冰川、白居寺，至日喀则','嘉措拉山口、绒布寺、珠峰大本营，住绒布','珠峰日出、加乌拉山口，回日喀则','扎什伦布寺，回拉萨','纳木措一日游','送机或送火车']
    def daily(route,day,activities,pointer,overnight=None):
        e=entity(route['id']+f'-d{day}','module',f'{route["names"]["zh"]} 第{day}天',pointer,route['destination_ids'][0],activities,1)
        fact(e,'activities',activities,pointer)
        if overnight:
            fact(e,'reference_accommodation',overnight+'；参考安排，未确认房型库存。',pointer)
            e['overnight']={'state':'known','value':overnight+'；参考安排，未确认房型库存。','evidence':evidence(pointer)}
        e['independent_sale']='not_allowed';route['module_ids'].append(e['id'])
    for d,activities in enumerate(b8days,1):daily(byid['en-b8'],d,activities,'3-s5-q13')
    next(f for f in byid['en-b8']['facts'] if f['key']=='itinerary_precision')['value']='本次英文资料提供B8完整8日参考安排，可读取itinerary逐日模块；具体日期预约、车程和房型库存仍需核实。'
    # Chinese maps are a separate catalogue family; never reuse their prices or maps for EN T5-G13.
    posters=json.loads((ROOT/'docs/business-import-20261206/tibet-poster-extracted-review.json').read_text(encoding='utf8'))['routes']
    for p in posters:
        e=entity('au-cn-'+p['candidate_id'].lower(),'route','澳洲中文 '+p['name'],'4-s3','tibet',p['name'],p['days'])
        fact(e,'service','中文导游拼团，最多6人；需要英文或双语导游时改为另行核价的包团。此处仅有本次海报与澳洲增补资料，旧版报价、完整包含项和旧介绍流程未重新提供。','4-s3')
        fact(e,'price_status','本次新资料未提供此线路的价格表，不能借用江南价格或英文私人团价格。','4-s3')
        for day in p['itinerary']:
            daily(e,day['day'],day['activities'],'4-s3',day.get('overnight_as_printed'))
            mod=byid[e['module_ids'][-1]]
            pe={'source_id':p['source_file'],'pointer':day['evidence_location'],'sha256':p['source_sha256'],'source_kind':'business_document'}
            mod['evidence']=[pe]
            for f in mod['facts']:f['evidence']=[pe]
            if mod.get('overnight'):mod['overnight']['evidence']=[pe]
        fact(e,'reference_scope','海报为参考行程；房型、供氧具体方式、票价包含范围未由海报确认。英文地图属于此中文产品的翻译，不属于外宾英文 T5～G13 产品。','4-s4')
        outline='；'.join(f"D{d['day']} {d['activities']}"+(f"（参考住宿：{d['overnight_as_printed']}）" if d.get('overnight_as_printed') else '') for d in p['itinerary'])
        fact(e,'route_outline',outline,'4-s3')
        e['facts'][-1]['evidence']=[{'source_id':p['source_file'],'pointer':'海报逐日行程','sha256':p['source_sha256'],'source_kind':'business_document'}]
        if p['candidate_id']=='W8':
            e['aliases']=['冬游','冬遊','冬季','winter','glaciers','frozen lakes','W8']
            e['themes']=['冬季冰川','winter glaciers']
        if p['candidate_id']=='A10':
            fact(e,'translation_conflict','A10中英文海报第4/5天顺序不同。本候选逐日以简体海报为依据；英文海报暂不展示，待校正。','4-s4')
        if p['candidate_id'] in ('P11','P9'):
            fact(e,'departure_reference','2027年3月20日至4月10日，周五、六、日、一为业务提供的参考出发安排；不代表实时确认成团或剩余名额。','4-s6')
    for code,days,title in [('p11',11,'Peach Blossom with Everest 桃花珠峰11日'),('p9',9,'Peach Blossom without Everest 桃花9日'),('w8',8,'Winter Glaciers 冬游8日')]:
        e=entity('en-'+code,'route',title,'3-s5-q10','tibet',title,days)
        fact(e,'service','外宾英文私人团；日期、价格与具体安排由顾问核实，不沿用中文拼团报价或赠品。','3-s5')
        if code.startswith('p'):
            fact(e,'season','2027年3月20日至4月10日参考出发期；花况受天气影响。9日不含珠峰与萨迦寺两天，细节需核对最终行程。','3-s5-q10')
            if code=='p11':
                days_en=['林芝接机、嘎拉桃花村','色季拉山口远眺南迦巴瓦（视天气）、鲁朗林海，至波密',
                    '波堆桃花谷、波密桃花沟、嘎朗湖、嘎朗王宫','秀巴古堡、巴松措，至拉萨',
                    '布达拉宫、大昭寺、药王山观景台、八廓街','扎基寺、色拉寺、帕邦喀寺桃花',
                    '羊卓雍措、卡若拉冰川、白居寺，至日喀则','加乌拉山口、绒布寺、珠峰大本营，住绒布',
                    '嘉措拉观景台、萨迦寺，回日喀则','扎什伦布寺、拉日铁路回拉萨','送机或送火车']
                for d,activities in enumerate(days_en,1):daily(e,d,activities,'3-s5-q11')
        else:fact(e,'season','约12月15日至2月20日，林芝、然乌、冰川、拉萨；冬游路线不含珠峰。来古关闭时替代方案须确认。冰湖开放及能否上冰必须现场核实，资料中的可行走表述不等于安全许可。','3-s5-q10')
        if code=='w8':
            e['aliases']=['冬游','冬遊','冬季','winter','glaciers','frozen lakes','W8']
            e['themes']=['冬季冰川','winter glaciers']
            e['summary']='English private winter glaciers, 8 days: Nyingchi, Laigu glacier viewed from its edge, frozen lake reference, Lhasa. No Everest; access and ice activity require local confirmation.'
    for id in ['en-b8','au-cn-b8']:
        fact(byid[id],'product_comparison','英文B8与澳洲中文精华8日是两条不同产品：英文B8的布达拉宫在D2、珠峰绒布过夜在D4、D7纳木措；中文精华8日D2扎基寺/色拉寺、D3布达拉宫、D5绒布过夜、D7扎什伦布寺及拉日铁路，不含纳木措。两版均有绒布一晚。以上为产品内容比较，未评定对特定年龄旅客的适宜性。','3-s5-q13')
        byid[id]['facts'][-1]['evidence']+=byid['au-cn-b8-d2']['evidence']
    j=entity('jiangnan-5d','route','上海苏杭乌镇5天微包团','1-s1','jiangnan','上海、苏州园林、乌镇西栅住一晚、杭州西湖；中文导游兼司机私人团。',5)
    b=entity('beijing-5d','route','北京5天微包团（本次新增知识）','2-s1','beijing','故宫、天坛、长城、胡同，按需求延伸；完整基础费用与酒店表未在本次提供。',5)
    fact(j,'included','持证导游兼司机、按人数5/7/9座VIP车、4晚四钻酒店（含乌镇西栅一晚）、早餐、行程门票和预约、上海机场专车接送、西湖游船、杭州足浴、上海地铁一日卡、所列保险、水及代订协助。代订协助不等于额外体验费用免费。','1-s7')
    fact(j,'excluded','不含机票、台胞证、午晚餐、小费、个人消费；迪士尼、加住、额外体验另核价。','1-s7')
    fact(b,'included_reference','本次增补说明赠送故宫珍宝馆、宫事颐庭下午茶、三轮车胡同游；预约和实际可用性须确认。未提供完整基础报价和酒店清单。','2-s1')
    for e,sid in [(j,'1-s10'),(b,'2-s3')]:
        bundles={};reference_ids=[]
        for g in sections[sid]['groups']:
            match=re.match(r'^(?:江南|北京) (\d+) 天',g['title'])
            if match and g['tables']:
                length=int(match[1]);m=entity(g['id'],'module',g['title']+'（参考组合）',g['id'],e['destination_ids'][0],g['text'],length)
                m['independent_sale']='not_allowed';reference_ids.append(m['id'])
                fact(m,'planning_scope','业务提供的可讨论参考组合，未核定独立价格、具体日期预约或实时交通；不能当作主推5天产品的固定逐日排法。',g['id'])
                for row in g['tables'][0][1:]:
                    if len(row)<3:continue
                    if row[0]=='Day 1–4' and length==5:
                        previous=bundles[4]
                        for day,mid in enumerate(previous['module_ids'],1):
                            daily(m,day,byid[mid]['facts'][0]['value'],g['id'],row[2])
                        continue
                    day=int(re.search(r'\d+',row[0])[0])
                    daily(m,day,row[1],g['id'],None if row[2]=='—' else row[2])
                bundles[length]=m
        fact(e,'planning_reference_ids',reference_ids,sid)
        fact(e,'planning_scope','新增组合是可讨论的参考积木，不是该5日产品的逐日确定排法；行车、预约、额外费用和最终安排须分别确认。','1-s10' if e==j else '2-s3')
    for lo,hi,amount in [(2,3,6680),(4,5,6480),(6,7,6280)]:
        id=f'jiangnan-reference-{lo}-{hi}'
        graph['prices'].append({'id':id,'product_id':j['id'],'supplier_id':'china2go','audience':'customer','kind':'reference',
            'amount':str(amount),'currency':'CNY','unit':'person','party_min':lo,'party_max':hi,'group_type':'private','children':'separate_quote',
            'reference_terms':{'description':'标准5天、双人一间、中文导游兼司机；业务提供全年参考表，未注明适用年份。',
                'exclusions':['春节、五一、十一价格另计','1人或8人及以上另核价','儿童及修改行程另核价'],
                'unconfirmed':['具体日期适用价格与实时资源；无当前年份确认'],'evidence':evidence('1-s7'),'status':'approved'},
            'evidence':evidence('1-s7'),'status':'approved'})
        j['offer_ids'].append(id)
    # Keep price arithmetic out of prose; missing unit is explicit, not inferred.
    graph['financial_terms'].extend([
        {'id':'jiangnan-single','product_id':j['id'],'kind':'room_supplement','description':'业务表单房差1100元，具体房型、日期适用及计价单位请确认。','amount':'1100','currency':'CNY','unit':'unknown','audience':'customer','status':'approved','evidence':evidence('1-s7')},
        {'id':'jiangnan-tip','product_id':j['id'],'kind':'tip','description':'业务建议导游兼司机每天30元，5天150元；原文未说明按人还是按团，不计算整团总额。','amount':'30','currency':'CNY','unit':'unknown','audience':'customer','status':'approved','evidence':evidence('1-s13')}])
    # All recommendation cards become small, searchable experience records.
    for sid,dest in [('1-s11','jiangnan'),('2-s4','beijing'),('3-s20','tibet')]:
        for g in sections[sid]['groups']:
            if not g['tables']:continue
            e=entity(g['id'],'experience',g['title'],g['id'],dest)
            for row in g['tables'][0]:
                if len(row)<2:continue
                key,value=row[0],row[1]
                if key=='推薦理由':e['summary']=value
                if key in ('推薦理由','適用與限制','關聯行程／可提供安排'):
                    fact(e,key,value,g['id'])
                else:fact(e,key,value,g['id'],audience='internal')
            # Physical access and safety are conditional, regardless of sales examples.
            if g['id']=='3-s20-q26':
                e['summary']='冬季蓝冰与雪景，冰川边缘观赏；开放与上冰许可需现场核实。'
                for f in e['facts']:
                    if f['key']=='推薦理由':f['value']=e['summary']
    # FAQ answers are evidence, not runtime flow controls. Unreviewed sensitive
    # items stay retained internally and get explicit safe summaries separately.
    sensitive={3,4,6,7,10,11,12,13,14,20,21,22,26,29,30,31,32,34,35,38,39,41,42}
    reviewed_answers={
        5:'本次业务为外宾提供带司机与导游的西藏行程，承接前按实际护照核实办理条件；不将这一服务口径当作当前官方法律结论。',
        8:'业务参考：初次西藏常讨论8～10天当地行程；较短可侧重拉萨，较长可讨论林芝、山南或其他延伸。澳洲往返交通需另计，未查询实际航班前不能保证往返各一天足够。',
        9:'纳木措是可讨论的圣湖体验。英文B8有独立纳木措日，其他产品按各自逐日安排确认，不把“多数行程都有”的宣传推广到所有线路。具体开放和路况需按日期核实。',
        19:'英文私人团住宿为可讨论的参考选择：国际品牌与藏式酒店均有，具体房型与供氧方式读取酒店条目；拉萨香格里拉为房间制氧机，不能照旧FAQ称弥散供氧。日喀则希尔顿与绒布旅馆可按相应线路讨论，未确认库存。',
        27:'资料表示可讨论成都等入藏衔接城市接送，需提供城市、实际航班、日期后核价；不包含在所有线路团费内，未连接实时航班，不能确认当前直飞航班或到达机场。',
        28:'车辆按人数、行李及团型确认。资料分别出现7～15座安排与2～6人9座VIP车两种描述，车型、年份、具体供氧设备未统一；本候选不承诺全部团都使用同一型号。',
    }
    for sid,dest in [('3-s15','tibet'),('1-s13','jiangnan')]:
        for i,g in enumerate(sections[sid]['groups'],1):
            if not g['answers']:continue
            e=entity(g['id'],'knowledge',g['title'],g['id'],dest)
            raw='\n'.join(g['answers'])
            if sid=='3-s15' and i in reviewed_answers:raw=reviewed_answers[i]
            restricted=(sid=='3-s15' and i in sensitive) or (sid=='1-s13' and i in {4,5,6,9,14})
            fact(e,'source_answer',raw,g['id'],audience='internal' if restricted else 'customer')
            if restricted:e['status']='imported'
    # Reviewed policy and service facts remain business-source statements, not law.
    e=entity('tibet-service','knowledge','西藏证件、年龄、导游、住宿、报价 Tibet permits age guide hotels quotation','4-s4','tibet',
             '按实际证件、团型和已知需求解释承接条件；英文私人团与中文拼团独立报价。')
    for key,value,p in [
        ('permit','本次业务承接口径：外国护照需约45天前提交入藏材料，并先核对入境大陆所用证件和进藏航班；不是法律保证。仅知道月份不足以判定不足45天。大陆身份证、港澳回乡证与台胞证的办理条件不同，按实际证件核实。','4-s4'),
        ('age','本次业务口径：65～75岁外国护照/回乡证旅客需事先说明身体情况，台胞证另需健康证明；75岁边界在中英文示例存在冲突，75岁及以上先由顾问确认承接，不宣称法律一律禁止或保证获批。供氧不能保证无高反；健康适宜性咨询医生。','4-s4'),
        ('guide','英文外宾产品为英文或双语私人团，2位起，价格由顾问核实；澳洲中文产品拼团为中文导游，最多6位。客户聊天语言不自动改变购买团型或包含的导游语言。','4-s4'),
        ('booking','没有实时机票或酒店预订工具。可整理需求和参考安排；不得说已查到实时航班、锁房或已提交许可。','3-s11'),
        ('food','外宾产品酒店早餐，午晚餐自理。导游可建议餐厅；素食、纯素、无麸质、清真需分别确认实际不吃什么，过敏与交叉污染不能保证。','3-s12'),
        ('hotel','英文私人团酒店属于参考选择，不能保证指定酒店。香格里拉、瑞吉为房间制氧机，不可笼统称弥散供氧。日喀则希尔顿、拉萨春秋富氧可作为有供氧的参考例子；房型及当日设施须确认。','3-s12'),
        ('payment','先订金后尾款，可咨询支付宝/微信付款、国际汇款、人民币尾款；金额、取消改期条件依实际合同，专员提供收款信息，AI不提供或生成账户。','3-s12'),
        ('scope','公开签证、航班、政策、节假日信息是该文档采集时的参考。未接入实时查询时明确待核实，不能当成当前官方结论。','3-s10')]:fact(e,key,value,p)
    # Hotel rows stay individually searchable; facilities are source references,
    # not a promise that the standard product includes the chosen hotel/room.
    for i,row in enumerate(sections['3-s12']['tables'][0][1:],1):
        if len(row)<7:continue
        h=entity(f'tibet-hotel-{i}','knowledge',row[2]+' '+row[3],'3-s12','tibet',
                 row[0]+'住宿参考；具体房型设施、价格和预订情况待核实。')
        h['aliases']=[row[2],row[3]]
        fact(h,'city',row[0],'3-s12')
        fact(h,'category_reference',row[4],'3-s12')
        oxygen=row[5].split('（')[0].split('；')[0]
        fact(h,'oxygen_reference',oxygen+'；来自业务资料，设施和使用时间需按具体房型及日期确认。供氧不保证避免高反。','3-s12')
        fact(h,'booking_scope','英文私人团可讨论的酒店参考，并非每条线路已包含或已预订；没有当前房价与房态。','3-s12')
        fact(h,'original_description',row[6],'3-s12',audience='internal')
    season=entity('jiangnan-seasons','knowledge','江南月份季节 花期 秋色 梅雨 Summer autumn spring','1-s8','jiangnan')
    fact(season,'season_reference','业务季节参考：3～4月花期与春色；5～6月绿意，6月中后可能梅雨；7～8月炎热；9～10月桂花及初秋；11月中～12月红枫银杏水杉秋色。实际花况和天气不保证，客户已选月份可按对应季节安排，不必强推其他月份。','1-s8')
    for g in sections['3-s16']['groups']:
        if g['answers']:
            e=entity(g['id'],'knowledge',g['title'],g['id'],'tibet')
            fact(e,'cultural_reference','\n'.join(g['answers']),g['id'])
    for g in sections['1-s9']['groups']:
        if g['answers']:
            e=entity(g['id'],'knowledge',g['title'],g['id'],'jiangnan')
            fact(e,'cultural_reference',g['answers'][0],g['id'])
    for sid,dest in [('1-s10','jiangnan'),('2-s3','beijing')]:
        g=next(g for g in sections[sid]['groups'] if g['id']==sid+'-q3')
        e=entity(g['id'],'knowledge',dest+' 交通时间参考 transport travel time',g['id'],dest)
        for row in g['tables'][0][1:]:
            fact(e,'transport_reference',{'from_to':row[0],'mode':row[1],'approximate_time':row[2],'scope':'业务表参考时间，非实时班次；市内接驳、候车和拥堵需另计。'},g['id'])
    for sid,family in [('3-s14','英文私人团'),('4-s5','澳洲中文产品')]:
        for i,row in enumerate(sections[sid]['tables'][0][1:],1):
            if len(row)<4:continue
            h=entity(f'{sid}-holiday-{i}','knowledge',f'2027澳洲 {row[0]} 假期参考 {family}',sid,'tibet')
            fact(h,'business_calendar_reference',row[1]+'。仅为业务提供的2027参考表，部分州由学期表推算；须核对客户所在州及实际休假，未独立验证官方日期。',sid)
            fact(h,'suggested_products',row[2]+'。参考选项，不代表假期一定够用；另需计算往返交通和客户可请假时间。',sid)
            fact(h,'source_notes',row[3],sid,audience='internal')
    # Extension source blocks are available as candidate knowledge, not advertised
    # as new independently saleable products.
    for sid in ['3-s18','1-s8','1-s9','2-s3','1-s10']:
        for g in sections[sid]['groups']:
            if not g['text'] or g['id'] in byid:continue
            dest='beijing' if sid.startswith('2') else ('jiangnan' if sid.startswith('1') else 'tibet')
            e=entity(g['id'],'knowledge',g['title'],g['id'],dest)
            e['status']='imported';fact(e,'source_reference',g['text'],g['id'],audience='internal')
    # All source image bytes are stored once by hash, including embedded previews.
    materials={}
    for img in intake['unique_blobs']:
        mid='m-'+img['sha256'][:24]
        ev=[{'source_id':img.get('name',f'HTML {img["source_id"]} image {img.get("index")}'),
             'pointer':img.get('alt',''),'sha256':img['sha256'],'source_kind':'business_document'}]
        material={'id':mid,'sha256':img['sha256'],'blob_path':img['blob_path'],'mime_type':img['mime_type'],
            'caption':img.get('name') or img.get('parent_text') or img.get('alt',''),
            'entity_ids':[],'status':'imported','usage_permission':{'state':'known','value':True,'evidence':ev},'evidence':ev}
        graph['materials'].append(material);materials[img['sha256']]=material
    def attach(e,img):
        m=materials[img['sha256']]
        if e['id'] not in m['entity_ids']:m['entity_ids'].append(e['id'])
        if m['id'] not in e['material_ids']:e['material_ids'].append(m['id'])
        m['status']='approved'
        return m['id']
    # Document-local references take precedence; ZIP high-resolution alternatives
    # are retained, not blindly substituted by a similar filename.
    for sid,dest in [('1-s11','jiangnan'),('2-s4','beijing'),('3-s20','tibet')]:
        for g in sections[sid]['groups']:
            if g['id'] not in byid:continue
            labels=g['tables'][0][0][1] if g['tables'] and len(g['tables'][0][0])>1 else ''
            for img in intake['images']:
                alias=img.get('asset_code') or img.get('alt','')
                if img['source_id'] in (sid[0],'zip-tibet-en','zip-beijing','zip-jiangnan') and alias and re.search(r'(?<![A-Za-z0-9])'+re.escape(alias)+r'(?![A-Za-z0-9])',labels):
                    # Prefer supplied originals for the same explicit document code.
                    family={'1':'zip-jiangnan','2':'zip-beijing','3':'zip-tibet-en'}[sid[0]]
                    originals=[a for a in intake['images'] if a['source_id']==family and a.get('asset_code')==alias]
                    original=originals[0] if len(originals)==1 else img
                    attach(byid[g['id']],original)
    for p in posters:
        img=next(i for i in intake['images'] if i.get('name')==p['source_file'])
        attach(byid['au-cn-'+p['candidate_id'].lower()],img)
    for sid,family in [('1-s10','zip-jiangnan'),('2-s3','zip-beijing')]:
        for group in sections[sid]['groups']:
            target=byid.get(group['id'])
            if not target or target['kind']!='module':continue
            for img in intake['images']:
                code=img.get('asset_code')
                if img['source_id']==family and code and re.search(r'(?<![A-Za-z0-9-])'+re.escape(code)+r'(?![A-Za-z0-9-])',group['text']):
                    attach(target,img)
    # Product-to-experience relationships come from each card's explicit route
    # references. B8 here belongs to the English table, never the Chinese poster.
    for g in sections['3-s20']['groups']:
        if g['id'] not in byid or not g['tables']:continue
        refs=next((row[1] for row in g['tables'][0] if len(row)>1 and row[0]=='關聯行程／可提供安排'),'')
        for code in ['T5','T6','A8','B8','C9','D9','E10','F11','G13']:
            if re.search(r'(?<![A-Z0-9])'+code+r'(?![A-Z0-9])',refs) and '待確認' not in refs:
                route=byid['en-'+code.lower()];exp=byid[g['id']]
                route['experience_ids'].append(exp['id'])
                for mid in exp['material_ids']:
                    m=next(m for m in graph['materials'] if m['id']==mid)
                    if route['id'] not in m['entity_ids']:m['entity_ids'].append(route['id'])
                    if mid not in route['material_ids']:route['material_ids'].append(mid)
    for route_id,sid in [('beijing-5d','2-s4'),('jiangnan-5d','1-s11')]:
        for g in sections[sid]['groups']:
            if g['id'] not in byid or not g['tables']:continue
            refs=next((row[1] for row in g['tables'][0] if len(row)>1 and row[0]=='關聯行程／可提供安排'),'')
            if '主推 5 天' in refs:
                byid[route_id]['experience_ids'].append(g['id'])
                for mid in byid[g['id']]['material_ids']:
                    m=next(m for m in graph['materials'] if m['id']==mid)
                    if route_id not in m['entity_ids']:m['entity_ids'].append(route_id)
                    if mid not in byid[route_id]['material_ids']:byid[route_id]['material_ids'].append(mid)
    # Ordered Jiangnan presentation, sourced directly from the business R-series.
    from bs4 import BeautifulSoup
    body=BeautifulSoup((OUT/sources['1']['name']).read_bytes(),'html.parser').select_one('.elementor-widget-theme-post-content')
    sec=next(s for s in body.select('.sec') if s.h2 and s.h2.get_text(' ',strip=True)=='行程介紹（照順序發，文字＋圖）')
    items=[]
    for node in sec.children:
        if not getattr(node,'name',None):continue
        if node.select_one('.say'):
            value=node.get_text(' ',strip=True)
            # R1 has alternatives; retain one reviewed reference introduction.
            if 'R-1（客人沒回人數）' in value:continue
            if 'R-12' in value:
                value='全程纯玩，不安排购物店；赔偿范围与金额以双方确认的有效合同为准。'
            else:
                value=node.select_one('.say').get_text(' ',strip=True)
            f=fact(j,'introduction',value,'1-s6');items.append({'id':f,'kind':'fact','reference_id':f})
        for image in node.select('img'):
            alias=image.get('alt','');img=next((i for i in intake['images'] if i['source_id']=='1' and i.get('alt')==alias),None)
            if img:
                originals=[i for i in intake['images'] if i['source_id']=='zip-jiangnan' and i.get('asset_code')==img.get('asset_code') and img.get('asset_code')]
                if len(originals)==1:img=originals[0]
                mid=attach(j,img);items.append({'id':f'jiangnan-intro-{len(items)}','kind':'material','reference_id':mid})
    if items:graph['introductions'].append({'id':'jiangnan-intro','product_id':j['id'],'version':VERSION,'items':items,'evidence':evidence('1-s6'),'status':'approved'})
    cfg=default_configuration('new-business-candidate');cfg['provider']='flash'
    cfg['name']='业务新资料 · 2026-12-06 · 开发演练'
    cfg['modes']['au_chinese']={**cfg['modes']['sales'],'name':'澳洲中文咨询','goal':cfg['modes']['sales']['goal']+' Prefer simplified Chinese initially, adapt to the guest. Offer WeChat or WhatsApp when useful. Market is context, never proof of nationality or passport. Chinese shared tours and English private tours are different products.'}
    cfg['modes']['en_advisor']={**cfg['modes']['sales'],'name':'英文顾问咨询','goal':'Help the guest explore and plan naturally here. Offer a useful full itinerary first; ask for email or WhatsApp only when the guest wants it. Prices for English Tibet private tours require specialist confirmation; keep answering useful questions here. Do not switch product or contact strategy merely because the guest changes language.'}
    for mode in ['sales','au_chinese','en_advisor']:
        cfg['modes'][mode]['core_skills']=['consultation','contact']
    cfg['skills']['consultation']['instructions']=cfg['skills']['consultation']['instructions'].replace(
        'Decide whether the missing information is in the catalogue or only the guest can supply it.',
        'Decide whether the missing information is in the catalogue or only the guest can supply it. A named holiday or season is not a month: retrieve the calendar for the guest location and year before comparing it with a tour window or saving calendar dates. Until sourced, retain the guest original holiday name as unresolved rather than turning your own estimate into their dates.')
    cfg['skills']['planning']['activate_on'].append({'tool':'calculate_dates','arguments':{}})
    cfg['skills']['contact']['instructions']='Treat contact as one optional next step connected to a concrete benefit after answering. Read the recent assistant messages as the record of invitations: if you already offered a channel and the guest moved on to another travel question, answer that question and leave the invitation open. Silence about a previous invitation is neither acceptance nor a new reason to repeat it. Renew it when the guest asks for the offered material or there is a materially new reason, and respect refusal or existing contact. In English-advisor mode first ask whether they want the fuller material; ask for email or WhatsApp after they accept. Keep helpful answers available here.'
    cfg['skills']['comparison']['instructions']='Compare the actual products using retrieved shared and different facts. Inspect daily order before claiming one plan gives more rest or adaptation time. A lower starting altitude, a hotel facility or a longer duration is a feature, not evidence that a trip is medically safer or easier for this particular guest. Explain supported trade-offs and what remains unknown; ask only what changes the decision. Missing a location from a short outline does not prove exclusion. Keep the guest chosen product separate from alternatives and do not switch it merely because their reply language changes.'
    cfg['identity']+=' This is a development rehearsal using business-supplied documents, not live booking. Respect the product family and evidence scope. Experience cards describe possibilities, not automatic inclusions in every route. Business policy sources are not independently verified official law. Do not claim real enquiries, bookings or outgoing messages occurred.'
    cfg['scoped_methods']['new_business_advice']={'summary':'Use new business recommendation cards and meaningful next-step help without turning examples into scripts.',
        'instructions':'For vague needs, choose one or two evidenced highlights, optionally one relevant image, explain why they fit and ask only a useful missing question. For an explicit route request deliver an available introduction; otherwise use sourced outlines without inventing a full day-by-day programme. Use facts from the actual product: English Tibet T5–G13 differs from Australian Chinese maps. Continue answering after refusal of contact. Acknowledgements need not end with another question. Planning examples are provisional, not availability or guaranteed benefits. The source proposals for mandatory questions, fixed fifth-edit handoff and third-day language change are pending business review, not automatic rules.',
        'service_modes':list(cfg['modes']),'evidence':evidence('3-s17')+evidence('4-s2'),'status':'approved'}
    # Explicit conflicts cover safety, missing bases and architectural differences.
    decisions=[
        {'issue':'英文外宾产品与中文地图不同','resolution':'分别保留12条英文线路与6条澳洲中文线路，不按天数或B8名称合并。'},
        {'issue':'北京基础报价/酒店、澳洲中文旧版价格/权益/介绍流程未重给','resolution':'仅导入本次确有的新增内容及海报。缺项保持未知；无旧库回填。'},
        {'issue':'江南表未注明年份，8人以上公式标内部','resolution':'2–7人仅作有条件参考价；内部公式不进入对客知识，节假日/儿童/定制另核价。'},
        {'issue':'每句必须问问题、固定第5次交接、沉默第3天改英文','resolution':'保留源要求待业务审核；候选按宪法采用上下文判断，未添加关键词拦截或自动换服务模式。'},
        {'issue':'资料声称平台卡/文件发不出去','resolution':'未证实渠道故障不说此理由；以实际可提供的行程、比较和顾问帮助邀请。'},
        {'issue':'年龄75岁边界、签证、航班和假期时间敏感','resolution':'按业务参考口径说明并由顾问核实，未导入为官方法律或精确实时航班；健康不做保证。'},
        {'issue':'氧气宣传与具体酒店表冲突','resolution':'酒店按具体设备取证，不宣传整车等同医学氧舱，不承诺防止高反。'},
        {'issue':'旧FAQ称拉萨香格里拉弥散供氧，酒店表写房间制氧机','resolution':'开发候选采用具体酒店表，替换FAQ投影；原文和差异保留，不能两套冲突答案同时供模型使用。'},
        {'issue':'英文车队7～15座与FAQ统一9座2025新车不一致','resolution':'保留人数与车型需确认，不承诺所有英文产品统一新车；具体车辆另核实。'},
        {'issue':'A10中英海报D4/D5不同','resolution':'本次中文日程采用简体海报；英文A10地图保留未启用，不能绑定英文E10产品。'},
        {'issue':'江南黄山宏村图片缺少','resolution':'保留无图知识，不用其他景点图片冒充。'},
        {'issue':'深圳延伸图片标注待补','resolution':'源文档明确空缺，不虚构深圳图片；扩展介绍保留来源待审核。'},
        {'issue':'全程无自费与可代订额外体验并存','resolution':'标准包含与可选加购分开，代订服务不等于代订项目免费。'},
    ]
    graph=Catalog.model_validate(graph).model_dump(mode='json');ReceptionConfiguration.model_validate(cfg)
    for e in graph['entities']:
        for ref in [*e['evidence'],*(r for f in e['facts'] for r in f['evidence'])]:
            sid=ref.get('pointer','').split('-q')[0]
            if sid in mapped:mapped[sid].append(e['id'])
    for item in [*graph['prices'],*graph['financial_terms'],*graph['introductions']]:
        for ref in item['evidence']:
            sid=ref.get('pointer','').split('-q')[0]
            if sid in mapped:mapped[sid].append(item['id'])
    coverage=[{'id':sid,'title':sections[sid]['title'],'sha256':hashlib.sha256(sections[sid]['text'].encode()).hexdigest(),
        'entities':list(dict.fromkeys(mapped[sid])), 'disposition':'structured_projection_and_source_retained' if mapped[sid] else 'source_retained_policy_or_reference_review',
        'source_retained':True} for sid in sections]
    save(OUT/'catalog.json',graph);save(OUT/'configuration.json',cfg);save(OUT/'review-decisions.json',decisions);save(OUT/'coverage.json',coverage)
    print(json.dumps({'entities':len(graph['entities']),'routes':sum(e['kind']=='route' for e in graph['entities']),
        'experiences':sum(e['kind']=='experience' for e in graph['entities']),'materials':len(graph['materials']),
        'usable_materials':sum(m['status']=='approved' for m in graph['materials']),'introductions':len(graph['introductions']),
        'source_sections':len(coverage),'prices':len(graph['prices'])}))
    return graph,cfg

if __name__=='__main__':build()
