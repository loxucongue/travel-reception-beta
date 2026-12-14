"""Convert reviewed boundaries into scoped sales methods, not response filters."""
from scripts.harbin_catalog_20261213 import read, candidate, WORK, write, PRODUCT, evidence, sha256, Path

def refine():
    snapshot=candidate()
    graph,cfg=snapshot['catalog'],snapshot['config']
    methods=cfg['scoped_methods']
    routes={e['id']:e for e in graph['entities'] if e['kind']=='route'}
    names=['Lhasa highlights','Lhasa and Shigatse','Lhasa, Nyingchi and Shigatse','Lhasa and Everest',
           'Nyingchi, Shannan, Lhasa and Shigatse','Nyingchi, Bomi, Lhasa and Shigatse','Nyingchi to Everest via Lhasa',
           'Sichuan to Tibet via G318','Ngari pilgrimage']
    review=dict(source_id=Path(__file__).name,sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                source_kind='operator_review',pointer='service distinctions / trial')
    outlines=[]
    for key,name in zip(('t5','t6','a8','b8','c9','d9','e10','f11','g13'),names,strict=True):
        r=routes['en-'+key]
        zh=r['names']['zh'].split('・')[-1]
        r['names']={'zh':zh,'en':str(r['duration_days']['value'])+' days · '+name}
        r['evidence'].append(review)
        for fact in r['facts']:
            if isinstance(fact['value'],str) and '由顾问核实' in fact['value']:
                fact['value']=fact['value'].replace('由顾问核实','另核').replace('本目录没有可套用的固定报价','按需求单独报价')
                fact['evidence'].append(review)
        r['aliases']=list(dict.fromkeys(r['aliases']+[key.upper()]))
        if not r['module_ids']:
            outlines.append(r['id'])
            r['facts'].append(dict(id=r['id']+'-accommodation-evidence',key='accommodation_spec',status='approved',
                 audience='customer',scope={},qualifier_fact_ids=[],valid_from=None,valid_until=None,schema_version=1,
                 value='Overnight locations, consecutive nights, hotel changes, room exclusivity, sharing and family occupancy are unconfirmed. A single-room charge is undetermined until actual occupancy and rate terms are checked. Private refers to the touring party. Only a preference can be recorded until accommodation is checked.',
                 evidence=[review,*r['evidence'][:1]]))
    if not {'en-t5','en-d9'}<=set(outlines):raise ValueError('Recheck overnight records')
    graph['rules'].append(dict(id='reviewed-overnight-scope',kind='method',key='overnight_scope',status='approved',
        scope={'product_ids':outlines},evidence=[review],value=
        'These are sightseeing outlines. For accommodation, explain what can be requested and what I still need to check. '
        'A private party concerns who tours together. Even family-only rooms, sharing, staying in one city overnight, hotel changes or the pace of each day are unconfirmed. '
        'The outline supports a list of visits only. For a slower pace, offer to check walking distance, day trips and substitutions. Equivalent views, accessible drop-offs, the only day away from town and changes to included stops are all unverified.'))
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
       'I am the guest’s own China2Go advisor. Answer their deciding question directly, in the latest language. When a group fare needs checking, speak in first person about what determines it. Keep the catalogue, colleagues and system terminology out of the conversation. '
       'Use the public title in the reply language or a short description in that language. Internal codes belong in tools. '
       'When summarizing, keep the guest party range separate from the minimum group size in product terms. A preferred group count is never the product minimum. Route outlines support stops, not hotel nights or availability. A previously flagged timing conflict remains unresolved until the guest clarifies it. Work conditionally from train times supplied by the guest. '
       'Use sourced reply for verified figures and conditions, consultation for explaining a choice. '
       'Use present.asked_for for questions in my messages. If they skip a question, leave it aside. When something worries them, explain what applies and one remaining check. Save persistent concerns in update_trip with their own words. '
       'If asked to stop, acknowledge briefly and finish. When they return, answer the new question.')
    cfg['modes']['au_chinese']['chinese_script']='Hans'
    for mode in cfg['modes'].values():
        if mode.get('proactive_contact'):
            mode['goal']='I am the guest’s point of contact throughout. Offer the next useful step in my own voice, including when I need to confirm a price. If the guest requests an answer here, keep helping here. When sharing elsewhere would genuinely help and the guest is open to it, offer once.'
    rule=methods.pop('winter_consultation')
    graph['rules'].append(dict(id='winter-sales',kind='method',key='winter-service',status='approved',
           scope={'product_ids':[PRODUCT]},evidence=rule['evidence'],value=rule['instructions'].replace(
           '一次留一个容易回答的问题，已知不再问。','客人愿意继续且需要补充时，问一件事。刚问过的先放下，结束交流时简短收尾。')+
           '图文已讲过路线，接话优先解决当前疑问或只问一个新问题。按顾虑挑一个能帮客人做决定的细节。怕冷可查 service 里的防寒准备或 accommodation_spec 的住宿，'
           '坐车查对应人数的参考车型图，关心行李时先了解箱数再核实，滑雪花费查 included，改住处查 accommodation_spec。照片只作示意。'
           '询价先讲逐团核价的依据，挑一项差异，接着只做一件事。有人数或时间时，若客人愿意交流，可提供能转发的费用清单，顺势一次邀联。'
           '例如「四位的团费要看出发日期。我可以把滑雪已经含的装备和另外要准备的分开列给你们，方便留个微信吗？」'))
    route['summary']='哈尔滨、雪乡、长白山、吉林九日冬季微包团 · Harbin, Snow Town and Changbai. Mandarin driver-guide, private tour for two or more.'
    # Give the agent the matching photo reference with each vehicle range.
    for f in route['facts']:
        if f['key']=='service' and '参考车型' in f['value']:
            bands=f['value'].removeprefix('参考车型按人数：').split('。')[0].split('；')
            assert len(bands)==5
            options=[]
            for label,code in zip(bands,['57','58','56','55','54'],strict=True):
                counts,vehicle=label.split('位',1)
                lo,hi=map(int,counts.split('–') if '–' in counts else [counts,counts])
                options.append(dict(min_guests=lo,max_guests=hi,vehicle=vehicle,
                                    material_id=ids['winter-HB'+code]))
            f['value']={'applies_by':'party_size','options':options,
                        'scope':'按人数提供参考车型，每档严格含上下限。车型图只展示外观或座位参考。实际车辆、行李件数与容量、车内设施均未确认。15位及以上另核。'}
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
    # Use the same reviewed image as the introduction. Only link it, do
    # not turn an image into room availability or a second room description.
    room=ids['winter-HB38']
    if room not in route['material_ids'] or not any(
            m['id']==room and m['status']=='approved' and m['caption']=='雪乡农家小院炕房'
            for m in graph['materials']):
        raise ValueError('Recheck the Snow Town farmhouse photo')
    rule['value']+=(
        f' 客人想看住宿时，雪乡农家炕房示意图的 material_id 是 {room}。'
        '先看之前展示的图片。没看过时可用 present recommendation 的 material_ids 单独展示，'
        '结合住宿条件回应顾虑，已经看过就承接新问题。图片不确认入住安排。')
    rule['value']=rule['value'].replace('人数明确再用对应车型参考图。','问车型且已知人数，只按该人数对应的档位用 present recommendation 展示一张参考车图。人数未定先说选车会看人数和行李。').replace('合作问到如实说','问能否同行时先明确无法和博主一起出发，再介绍客人自己的选择。合作关系单独问到才查 cooperation 如实说')
    rule['value']+=' 需要规划交通时了解出发地。讨论改天数时，把刚才的备选天数和各自送机点放在一起回答，先问清想按哪版继续。滑雪和儿童项目按年龄另核，没有固定年龄门槛资料。需要核价时我来核，按客人希望的渠道继续。客人没指定渠道且已提供人数或时间，可用费用明细邀请一次，替代重复追问。客人需要官方入口时查 official_contact。'
    rule['value']+=' 想落实旺季档期、非冰雪季重排、15人以上团、英文导游安排、特殊证件、健康顾虑或未列景点时，先答有依据的部分，再用 handoff 记录具体待核事项。泛问能否安排和要求落实分开。'
    rule['evidence']+=[evidence('cn','39, 172–190, 197, 275, 425–426'),evidence('en','97–100, 237, 292–318, 359')]
    cfg['scoped_methods']['sales_consultation']['instructions']=cfg['scoped_methods']['sales_consultation']['instructions'].replace(
        '先給他用來做決定的答案，再考慮要不要問。','先給他用來做決定的答案。報價卡已列出人數及金額，接話請聚焦下一步能提供的幫助，避免重抄數字。同行人數未定時用「你們」稱呼。只有下限時仍保留「至少」，分房方式要另核，不能從奇數推定單房差。上一輪問過的事還沒回，先放下。客人補充是朋友同行，可以提供方便共同討論的比較，這次不用再問日期。年份未確認時沿用產品年份做有條件的參考，不替客人認定。')
    # Keep service scope separate from rapport and the next useful sales step.
    for f in route['facts']:
        if f['key']=='accommodation_spec':
            f['value']+=' 雪乡按家庭分房，家庭组数、每间容量和实际间数均待核，不能用总人数除以二。参考方案保留雪乡一晚。取消这一晚属于另行设计，替代住宿地、车程和差价待核。'
            f['evidence'] += [evidence('cn','83, 107, 243'),review]
            f['evidence'].append(evidence('cn','331–332'))
    # Carry required conditions through narrow reads. The catalogue handles
    # visibility, scope and recursive evidence; never copy the bare values.
    by_key={f['key']:f for f in route['facts'] if f['key']!='service'}
    conditions={
        'transport':['planning_scope','arrival_departure'],
        'route_outline':['arrival_departure','accommodation_spec'],
        'lodging':['accommodation_spec'],
        'accommodation_spec':['planning_scope'],
    }
    for field,refs in conditions.items():
        by_key[field]['qualifier_fact_ids']=[by_key[k]['id'] for k in refs]
    by_key['planning_scope']['value']={
        'alternative_plans':by_key['planning_scope']['value'].splitlines(),
        'return_airport_status':{
            '5_days':'牡丹江或返回哈尔滨，订票前确认',
            '6_days':'延吉，订票前确认',
            '7_days':{'state':'unknown','scope':'机场未定。没有依据推荐或排除任何机场，先核实改排后的行程。'},
            '9_days':'长春或哈尔滨为候选，先由我们核实散团点与时间，客人不能自行指定。'},
    }
    by_key['service_scope']['key']='source_service_scope'
    by_key['service_scope']['qualifier_fact_ids']=[by_key['planning_scope']['id']]
    cfg['skills']['contact']['instructions']=(
        '先看客人想怎麼繼續。只有客人明說想在這裡收到回覆或估價，才記 current_platform。單純問團費、報人數都沒有指定聯絡方式，保留原本的意願。要停止就簡短答應並結束。其他願意交流的客人，讓對方有理由自願留下聯絡方式。已談到具體行程又要核價、想拿資料或跟親友商量，這就是一次自然的邀請機會。'
        '客人答應稍後給資料時，簡短確認就好，留給他處理的時間。先給一條解決顧慮的資訊，再挑一件能幫他做決定的事。若本輪適合邀請，只問一次方便的聯絡方式，先放下日期和人數等問題。例如已有人數或日期、需要另核費用：「我把這一晚怎麼住、哪些費用已經含了整理給你們一起看，方便留個微信嗎？」按產品和當前語言選渠道。'
        '首次邀請請連同答案一起交付。有報價卡用 present reply 的 invitation，其他情況用 present contact_invitation。asked_for 的 channel 只是提問標記，不能代替邀請回執。客人主動同意後再承接所選渠道。先確認對方意願；要求留在這裡、原平台服務、已拒絕、邀過未回或已留資，繼續原地服務。'
        +'update_communication'+cfg['skills']['contact']['instructions'].split('update_communication',1)[1])
    contact=cfg['skills']['contact']
    before,marker,after=contact['instructions'].partition('收到資料而且同意接續、或客人要求真人時')
    if not marker:
        raise ValueError('Review changes to contact handoff scope')
    contact['instructions']=(
        before+'客人同意核價、整理或稍後回覆時，我用 present(kind=consultation, commitment) 記下答應的事，繼續接待。'
        '收到可用聯絡資料且同意接續，簡短說我會按約定方式聯絡，未問到的細節放內部備註。已留資同意接續、客人要求真人或有適用的強制交接要求時'+after)
    cfg['scoped_methods']['sales_consultation']['instructions']+=(
        '沿用客人的日常用語和語系，不自行換方言。核價由我跟進，沒現成價格時直接說清要核對什麼。'
        '同意核價是待辦，保留未定條件、繼續在這裡接待。交接時只簡短確認下一步，詳細條件放在內部紀錄。')
    # Make the source scope available alongside narrowly selected facts.
    reference={e['id']:e for e in graph['entities'] if e['id'] in ('3-s15-q3','3-s15-q12')}
    for key in ('3-s15-q3','3-s15-q12'):
        entry=reference[key]
        fact=next(f for f in entry['facts'] if f['key']=='reviewed_reference')
        if key=='3-s15-q12':
            old='机票不包含；'
            if old not in fact['value']:
                raise ValueError('Check the flight reference scope')
            fact['value']=fact['value'].replace(old,'仅该澳洲参考报价不含机票，其他产品的机票条款另核；')
        else:
            fact['value']+=' 个案所需证件和办理先后顺序均待核，未确定必须先取得签证。'
        entry['summary']=fact['value']
        entry['evidence'].append(review)
        fact['evidence'].append(review)
    for key in ('en-p9','en-p11'):
        product=routes[key]
        product['names']['en']=product['names']['zh'].split(' 桃花')[0]+' · English private tour'
        product['evidence'].append(review)
        service=next(f['id'] for f in product['facts'] if f['key']=='service')
        season=next(f for f in product['facts'] if f['key']=='season')
        season['qualifier_fact_ids']=list(dict.fromkeys([*season.get('qualifier_fact_ids',[]),service]))
    for key in outlines:
        product=routes[key]
        level=next(f['id'] for f in product['facts'] if f['key']=='itinerary_precision')
        outline=next(f for f in product['facts'] if f['key']=='route_outline')
        outline['qualifier_fact_ids']=list(dict.fromkeys([*outline.get('qualifier_fact_ids',[]),level]))
    route['summary']+=' 哈尔滨出发，吉林市游览结束，长春或哈尔滨送机送站地点待核。'
    route['evidence'].append(review)
    cfg['skills']['reengagement']['instructions']=(
        'On scheduled review, check the last guest concern, my last offer, asked_for history, recent_visible_topics and previous card reasons as already shown. '
        'Choose one fresh fact, a relevant unused photo or a light question that resolves a specific doubt. '
        'When there is already an unanswered question, offer one new detail and let the guest decide whether to respond. An acknowledgment can end the turn. A pending price check is not a result. Read the itinerary before assuming a gap. '
        'If a condition such as travel document type is still unanswered, it stays open. Leave that subject aside rather than selecting a branch for the guest. Keep the guest’s party range and service variant. A vehicle is an example. Consecutive nights at the same location do not settle the hotel, room or capacity. '
        'When the guest is taking the next step themselves (getting a QR code, checking dates, consulting family), give them time. Prefer wait over another reminder or another intake question. Wait if nothing helpful is new or they asked to stop.')
    cfg['skills']['pricing']['instructions']=(
        'Keep the selected product, party range, age and original currency. Show each recorded fare with its scope once. When already explained, answer the new question directly. '
        'For an individual quote, briefly explain what determines the price and one cost distinction. Use a short guest-facing explanation such as “我得按出发日期和你们的人数核价。” or “I’ll need your travel dates to check the fare for your group.” Technical lookup details stay internal. '
        'When optional_next_step is offered and the guest wants help beyond the current chat, or is actively pricing the trip and open to contact, '
        'prefer a single invitation with the breakdown over an intake question. The date can remain undecided. '
        'Keep an estimate here when requested. Reference vehicles and occupancy are subject to confirmation. '
        'An excluded item has no established fee unless the charge itself is documented.')
    cfg['scoped_methods']['sales_consultation']['instructions']=methods['sales_consultation']['instructions'].replace(
        '上一輪問過的事還沒回，先放下。','用 present.asked_for 記下我本輪問的項目。客人沒接的問題先放下，給他一個還沒談過的實用細節。')
    cfg['scoped_methods']['sales_consultation']['instructions']+=(
        ' 客人希望在这里看资料，能提供就当下展示。约定稍后交付需先确认时间和要办的事。')
    from beta.catalog_release import compile_catalog_release
    return compile_catalog_release(cfg,graph,trial=True)

if __name__=='__main__':
    result=refine()
    write(WORK/'trial.json',result)
    print(result['digest'])
