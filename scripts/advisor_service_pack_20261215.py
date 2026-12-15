"""Development-only editorial changes to a pinned catalog, never an active release."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path

BASE_DIGEST='28e2221e76dc723731455ac23325ff0671c6adac0195c20efa30393f2ef7b58f'

# Editorial assignments, resolved once at compile time. These groups are
# neither customer classifiers nor runtime defaults for new destinations.
STAYS={'au-cn-p11':4,'au-cn-p9':4,'au-cn-b8':1,'au-cn-l8':3,'au-cn-a10':3,'au-cn-w8':5}
PRIVATE=('en-t5','en-t6','en-a8','en-b8','en-c9','en-d9','en-e10','en-f11','en-g13')
SEASONAL=('en-p11','en-p9','en-w8')


def enrich(graph):
    graph=deepcopy(graph)
    active={x['id']:x for x in graph['entities'] if x['status']=='approved'}
    packs={x['product_id']:x for x in graph['introductions'] if x['status']=='approved'}
    review=dict(source_kind='operator_review',source_id=Path(__file__).name,
                sha256=sha256(Path(__file__).read_bytes()).hexdigest())
    def add(rid,section,copy,keys,after=None,modules=()):
        route=active[rid]
        evidence=[]
        for key in keys:
            fact,=[f for f in route['facts'] if f['key']==key and f['status']=='approved' and f['audience']=='customer']
            evidence.extend(fact['evidence'])
        for day in modules:
            overnight=active[route['module_ids'][day-1]]['overnight']
            if overnight['state']!='known' or not overnight['evidence']:
                raise ValueError('Missing overnight reference')
            evidence.extend(overnight['evidence'])
        pack=packs[rid]
        ref=f'{rid}-advisor-{section}'
        proof=dict(review,pointer=ref)
        zh,hans,en=copy
        if not evidence or not all((zh,hans,en)) or any(f['id']==ref for f in route['facts']):
            raise ValueError('Review introduction references')
        route['facts'].append(dict(id=ref,key='introduction_copy',audience='customer',status='approved',
             value=dict(zh=zh,en=en,by_mode={'au_chinese':{'zh':hans}}),evidence=[*evidence,proof]))
        pack['items'].insert(after if after is not None else len(pack['items']),
                             dict(id=ref+'-text',kind='fact',reference_id=ref))
        pack['version']='advisor-20261215-'+review['sha256'][:12]
        pack['evidence'].append(proof)

    for rid,start in STAYS.items():
        nights=range(start,start+3)
        labels=[active[active[rid]['module_ids'][day-1]]['overnight']['value'] for day in nights]
        if len(set(labels))!=1 or '拉萨' not in labels[0]:
            raise ValueError('Recheck location and sequence')
        add(rid,'stay',(
            f'如果比較在意一直換飯店，可以看一下拉薩這段～參考安排是第 {start} 到 {start+2} 晚在拉薩連住三晚，實際飯店再按日期確認。',
            f'如果担心一路换酒店，可以看看拉萨这段，参考安排是第 {start} 到 {start+2} 晚在拉萨连住三晚，实际酒店再按日期确认。',
            f'If you’d rather avoid frequent hotel changes, nights {start} to {start+2} are all in Lhasa on the sample itinerary. The hotel still needs confirming for your dates.'),
            [],after=6 if start>=4 else 4,modules=nights)
        add(rid,'service',(
            '這團不排購物站，時間就留給沿途的風景。路上也會找合適的地方停下來休息、上洗手間～',
            '这团不安排购物店，时间就留给沿途的风景。路上也会找合适的地方停车休息、上洗手间。',
            'There are no shopping stops on this tour. Along the drive we’ll stop at suitable places for breaks and restrooms.'),
            ['shopping','travel_pace'])
    for rid in PRIVATE:
        add(rid,'service',(
            '兩位起就可以自己一團，不用等其他人湊團。這條有英文或雙語導遊的安排，團費按出發日、人數和住宿等需求另核。',
            '两位起就可以自己一团，不用等其他人凑团。这条有英文或双语导游的安排，团费按出发日、人数和住宿等需求另核。',
            'Two or more of you can travel as a private party, with an English-speaking or bilingual guide. We’ll check the price for your dates, group size and accommodation preferences.'),
            ['service'])
    for rid in SEASONAL:
        add(rid,'service',(
            '這是私人團，同行的就是您自己的親友。這一季的日期、行程細節和費用要另外確認。',
            '这是私人团，同行的就是您自己的亲友。这一季的日期、行程细节和费用要另外确认。',
            'You’ll travel as a private party. Dates, arrangements and pricing for this season need to be checked separately.'),
            ['service'])
    add('jiangnan-5d','service',(
        '幾個城市換著玩，最省事的是有車接送，帶著行李也不用自己找車。車型會按同行人數安排。',
        '几个城市换着玩，省心的地方是有车接送，带着行李也不用自己找车。车型会按同行人数安排。',
        'The driver-guide takes you between the cities, so there’s no need to find a ride with your luggage. Vehicle size depends on your group.'),
        ['included'],after=2)
    add('beijing-5d','service',(
        '如果想逛胡同又擔心走太久，可以把三輪車胡同遊排進討論，這一段就能坐著看老北京。實際安排要看當天的預約。',
        '如果想逛胡同又担心走太久，可以考虑坐三轮车看老北京。实际安排要看当天的预约。',
        'If you’d like to see the hutongs with less walking, a rickshaw ride is one option. We’ll need to check reservations for your dates.'),
        ['included_reference'])
    # The existing winter pack already covers the private car, occupancy and
    # bathroom. Preserve its custom bilingual maps and sequence.
    return graph
