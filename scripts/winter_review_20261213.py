"""Convert reviewed boundaries into scoped sales methods, not response filters."""
from scripts.harbin_catalog_20261213 import read, candidate, WORK, write, PRODUCT, evidence, sha256, Path

def refine():
    snapshot=candidate()
    graph,cfg=snapshot['catalog'],snapshot['config']
    methods=cfg['scoped_methods']
    routes={e['id']:e for e in graph['entities'] if e['kind']=='route'}
    names=['Lhasa highlights','Lhasa and Shigatse','Lhasa, Nyingchi and Shigatse','Lhasa and Everest',
           'Nyingchi, Shannan, Lhasa and Shigatse','Nyingchi, Bomi and Lhasa','Nyingchi to Everest via Lhasa',
           'Sichuan to Tibet via G318','Ngari pilgrimage']
    review=dict(source_id=Path(__file__).name,sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                source_kind='operator_review',pointer='service distinctions / trial')
    outlines=[]
    for key,name in zip(('t5','t6','a8','b8','c9','d9','e10','f11','g13'),names,strict=True):
        r=routes['en-'+key]
        zh=r['names']['zh'].split('・')[-1]
        r['names']={'zh':zh,'en':str(r['duration_days']['value'])+' days · '+name}
        r['evidence'].append(review)
        r['aliases']=list(dict.fromkeys(r['aliases']+[key.upper()]))
        if not r['module_ids']:
            outlines.append(r['id'])
            r['facts'].append(dict(id=r['id']+'-accommodation-evidence',key='accommodation_spec',status='approved',
                 audience='customer',scope={},qualifier_fact_ids=[],valid_from=None,valid_until=None,schema_version=1,
                 value='Overnight locations, consecutive nights, hotel changes, room exclusivity, sharing and family occupancy are unconfirmed. Private refers to the touring party. Only a preference can be recorded until accommodation is checked.',
                 evidence=[review,*r['evidence'][:1]]))
    if not {'en-t5','en-d9'}<=set(outlines):raise ValueError('Recheck overnight records')
    graph['rules'].append(dict(id='reviewed-overnight-scope',kind='method',key='overnight_scope',status='approved',
        scope={'product_ids':outlines},evidence=[review],value=
        'These are sightseeing outlines. For accommodation, explain what can be requested and what I still need to check. '
        'A private party concerns who tours together. Even family-only rooms, sharing, staying in one city overnight, hotel changes or the pace of each day are unconfirmed. '
        'Describe the places visited, not an inferred overnight pattern.'))
    t5=routes['en-t5']
    for obj in [t5,*[f for f in t5['facts'] if f['key']=='route_outline']]:
        field='summary' if obj is t5 else 'value'
        obj[field]='Five days focused on Lhasa, with visits to the Potala Palace, Jokhang Temple and Barkhor Street, lake and glacier scenery, the Princess Wencheng show and an excursion to Namtso. Overnight arrangements to be checked.'
        obj['evidence']=[*obj['evidence'],review]
    route=routes[PRODUCT]
    route['aliases']+=['J Travel','JTravel','Janice','Jaguar','JLv','J的旅','J旅攻略','J旅冰雪團','雪鄉','長白山','霧凇','Harbin winter','Northeast China','冰城','吉林','延吉','Changbaishan','Xuexiang']
    route['aliases']=list(dict.fromkeys(route['aliases']))
    # Keep identifiers in provenance/arguments, not in captions or customer titles.
    ids={}
    for m in graph['materials']:
        if m['id'].startswith('winter-HB'):
            ids[m['id']]='m-'+m['sha256'][:24]
            m['id']=ids[m['id']]
            m['caption']=m['caption'].split(' ',1)[1].split('（示意，非包含凭据）')[0]
    for e in graph['entities']:
        e['material_ids']=[ids.get(v,v) for v in e['material_ids']]
    for intro in graph['introductions']:
        if intro['product_id']!=PRODUCT:continue
        for i,item in enumerate(intro['items']):
            item['id']='winter-opening-'+str(i+1)
            if item['kind']=='material':
                item['reference_id']=ids[item['reference_id']]
                if item.get('material_by_language'):
                    item['material_by_language']={k:ids[v] for k,v in item['material_by_language'].items()}
    for f in route['facts']:
        if f['key']=='service' and '参考车型' in f['value']:
            import re
            f['value']=re.sub(r' HB\d+', '', f['value'])
    cfg['skills']['consultation']['instructions']=(
       'I am the guest’s own China2Go advisor. Answer their deciding question directly, in the latest language. '
       'Use the public itinerary title and describe the experience. Internal codes belong in tools. '
       'Keep product facts, preferences and arrangements still to be checked distinct. A scenic outline gives stops, not overnight stays or availability. '
       'Use sourced reply for verified figures and conditions, consultation for explaining a choice. '
       'If I have just asked for dates or party size and the guest asks something else, answer that and give them room. '
       'If asked to stop, acknowledge briefly and finish. When they return, answer the new question.')
    cfg['modes']['au_chinese']['chinese_script']='Hans'
    for mode in cfg['modes'].values():
        if mode.get('proactive_contact'):
            mode['goal']='I am the guest’s point of contact throughout. Offer the next useful step in my own voice, including when I need to confirm a price. Earn a voluntary contact by explaining what I can check, then continue here if preferred.'
    rule=methods.pop('winter_consultation')
    graph['rules'].append(dict(id='winter-sales',kind='method',key='winter-service',status='approved',
           scope={'product_ids':[PRODUCT]},evidence=rule['evidence'],value=rule['instructions'].replace(
           '一次留一个容易回答的问题，已知不再问。','留一个容易回答的问题。刚问过的内容尚未得到回应也先放下。')))
    route['summary']='哈尔滨、雪乡、长白山、吉林九日冬季微包团 · Harbin, Snow Town and Changbai. Mandarin driver-guide, private tour for two or more.'
    # Give the agent the matching photo reference with each vehicle range.
    for f in route['facts']:
        if f['key']=='service' and '参考车型' in f['value']:
            bands=f['value'].removeprefix('参考车型按人数：').split('。')[0].split('；')
            assert len(bands)==5
            f['value']={'options':[dict(range_and_vehicle=label,material_id=ids['winter-HB'+code])
                          for label,code in zip(bands,['57','58','56','55','54'],strict=True)],
                          'scope':'参考车型，以实际安排为准。15位及以上另核。'}
        if f['key']=='service' and '有合作' in f['value']:
            f['value']='J旅按自己的偏好规划，偏长白山、延吉。没有跟博主一起出发的活动，不能一起走或同团同车。客人独立选日期、自己一团。九日是我们推荐给首次来东北客人的参考线。'
    add_facts=[
        ('dietary_needs','439–440','哈尔滨和延吉可协助找清真餐厅、安排素食。各站餐饮和特殊要求逐一确认。'),
        ('cooperation','396–400','客人问合作时可如实说明：J旅自排行程，我们协助车和司机，确有合作。'),
        ('lodging','295–316','哈尔滨、牡丹江、延吉、吉林等参考酒店按出发日另核。雪乡为独立卫浴炕房。')]
    for key,span,body in add_facts:
        route['facts'].append(dict(id=PRODUCT+'-'+key,key=key,status='approved',audience='customer',
                                    value=body,evidence=[evidence('cn',span)]))
    contacts={read(WORK/(key+'.json'))[str(line)] for key,line in [('cn',36),('en',93)]}
    official,=contacts
    if not official.startswith('https://wa.me/') or not official.split('/')[-1].isdigit():
        raise ValueError('Recheck public WhatsApp')
    route['facts'].append(dict(id=PRODUCT+'-office-contact',key='official_contact',status='approved',audience='customer',
        value='官方 WhatsApp '+official+'，联系时说明哈尔滨九日。',evidence=[evidence('cn','35–37'),evidence('en','92–94')]))
    rule=graph['rules'][-1]
    assert rule['id']=='winter-sales'
    rule['value']=rule['value'].replace('人数明确再用对应车型参考图。','问车型且已知人数，按 service 对应的 material_id 用 present recommendation 展示一张参考车图，实际安排另核。').replace('合作问到如实说','问能否同行时先明确无法和博主一起出发，再介绍客人自己的选择。合作关系单独问到才查 cooperation 如实说')
    rule['value']+=' 聊完方向后先了解出发地。滑雪和儿童项目按年龄另核，没有固定年龄门槛资料。需要核价时我来核，结合人数或出发时间说明下一步，邀请用 present contact_invitation。客人需要官方入口时查 official_contact。'
    rule['value']+=' 想落实旺季档期、非冰雪季重排、15人以上团、英文导游安排、特殊证件、健康顾虑或未列景点时，先答有依据的部分，再用 handoff 记录具体待核事项。泛问能否安排和要求落实分开。'
    rule['evidence']+=[evidence('cn','39, 172–190, 197, 275, 425–426'),evidence('en','97–100, 237, 292–318, 359')]
    cfg['skills']['contact']['instructions']=(
        '用我承接，一次只推進一件事。當客人已說明想去哪、同行情況，正在詢價、想帶回去商量或索取資料，此時最有用的是解決具體顧慮。'
        '先給能答的內容，若還要分日期核價或整理給家人看，主動用 present(kind=contact_invitation) 在同一則邀請。例如「我可以把兩種走法和車程整理給您跟家人看，方便留個微信或 WhatsApp 嗎？」按市場選渠道。'
        '不等資料全齊。留在原平台的模式、剛邀未回、已留或已拒絕時在原處繼續幫忙。客人要求停止就簡短確認，讓客人主動回來。'
        +cfg['skills']['contact']['instructions'].split('\n')[-1])
    cfg['scoped_methods']['sales_consultation']['instructions']=cfg['scoped_methods']['sales_consultation']['instructions'].replace(
        '先給他用來做決定的答案，再考慮要不要問。','先給他用來做決定的答案。上一輪問過的事還沒回，就讓它待確認，先回應這次說的。年份未確認時沿用產品年份做有條件的參考，不替客人認定。')
    from beta.catalog_release import compile_catalog_release
    return compile_catalog_release(cfg,graph,trial=True)

if __name__=='__main__':
    result=refine()
    write(WORK/'trial.json',result)
    print(result['digest'])
