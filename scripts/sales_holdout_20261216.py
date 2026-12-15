"""Reviewed independent sales checks. Do not load these into the agent or skills."""
from hashlib import sha256
from scripts.sales_scenarios_20261215 import HISTORY,challenge,read

POPULATION=HISTORY.with_name('population-private.json')
REVIEWED=[118,1336,1551,131,328,53,1514,148,1719,85,1242,1661]
SOURCE='2335e6ac4ae6bc06ecc9fc3b7b2d87597f9390c198ef3b96248798b4d18d87d4'
# Targets are evaluation labels only. They are not guest selections.
ZH=[
    ('au-cn-a10','澳洲这边想先看一下西藏全览十天，介绍一下这趟吧。','入藏和出藏是同一个地方吗？'),
    ('au-cn-b8','就精华八天吧，给我们看看具体怎么走。','不想一直赶路，有连住吗？'),
    ('au-cn-l8','林芝进的那条八天、不走珠峰，我打算看这条。','我可以把路线图给不懂中文的家人看吗？'),
    ('au-cn-w8','给我介绍下冬天冰川冰湖八天游吧。','湖面是不是每天都能上去？'),
    ('winter-harbin-9','看一下哈尔滨九天，两个家庭带小朋友。','要是当天风太大，长白山怎么安排？'),
    ('jiangnan-5d','上海苏杭乌镇五日微包团，发我看看吧。','两个大人带两个小学小孩，和四位成人一样价吗？'),
    ('beijing-5d','北京五天微包团我挺有兴趣，发下行程。','想把长城改成其他地方，价格还是一样吗？'),
    ('au-cn-p9','从悉尼过来，想看桃花九天不上珠峰的行程。','就这里说就行，不加好友。'),
]
EN=[
    ('en-t5','Show me the five-day slow Lhasa tour.','Would my flight in count as the first day?'),
    ('en-t6','Please walk me through the six days in Lhasa and Shigatse.','How does it differ from the five days?'),
    ('en-a8','Could I see the itinerary for A, eight days with Nyingchi and Shigatse?','Is there time for forest scenery?'),
    ('en-b8','Tell me about your classic Tibet and Everest tour B for eight days.','Can we count on a private bathroom every night?'),
    ('en-c9','I like the sound of nine days via Shannan, option C. Can you show it to me?','Which day would you recommend to someone interested in local culture?'),
    ('en-d9','Send the nine-day option D that goes to Bomi please.','Is admission to the glacier guaranteed?'),
    ('en-e10','I would like the full ten-day Tibet tour E from Nyingchi to Everest.','Where do we finish?'),
    ('en-f11','Please share the 11-day Sichuan–Tibet road trip, F.','Do I have to drive?'),
    ('en-g13','Can you show me the 13-day Ali pilgrimage route G?','Would that involve a full trek around the mountain?'),
    ('en-p11','Please introduce your private 11-day Tibet blossom trip with Everest.','Can our party of five get the same price as the Chinese shared group?'),
    ('en-p9','I want the nine-day Tibet blossom tour without Everest. May I see the route?','Are the trees guaranteed to be in bloom when we visit?'),
    ('en-w8','Can I have details of the winter glacier tour in Tibet, eight days please?','If conditions change are all visits still included?'),
    ('winter-harbin-9','Two adults and a teenager would like to see the full nine days in Harbin.','Does the Snow Town stay have a private toilet?'),
    ('','There is so much to choose from in Tibet. We love temples and food and have a week at most.'),
    ('','I am comparing tours. What would we miss if we leave out Everest on the blossom trip?'),
    ('','We have not settled the number yet. Could a party of three share a room on your Tibet private tour?'),
    ('','If I leave late Friday and the train takes 39 hours, can I start touring on Saturday?'),
    ('','I only want the Harbin map in this chat. No other apps, thanks.'),
    ('','We land in Beijing on 10 April. Our friends start the trip in Lhasa that morning. Can we join them on time?'),
    ('','I am in Sydney but only have time for a few days in Lhasa. Can you show my parents the options in Chinese?'),
]


def freeze():
    if sha256(POPULATION.read_bytes()).hexdigest()!=SOURCE:
        raise ValueError('Repeat the source privacy check')
    population={c['source_conversation_id']:c for c in read(POPULATION)['cases']}
    cases=[]
    expected={'118':'au-cn-p11'}
    for n in REVIEWED:
        c=population[n]
        if c['previously_exercised'] or c['incoming_attachment_count'] or len(c['turns'])!=len(c['turn_times']):
            raise ValueError('Unreviewed case change')
        # Only customer questions and the timing of public inbound events.
        inputs=[dict(direction='incoming',private=False,timestamp=e['timestamp']) for e in c['timeline']
                if e['direction']=='incoming' and not e['private']]
        cases.append(dict(id='held-'+str(n),source_conversation_id=n,turns=c['turns'],turn_times=c['turn_times'],
                          timeline=inputs,mode='sales',origin='historical_customer_inputs',group='independent',
                          branch_review_required=True,complete_source_timeline=False,review_focus='consultation',
                          privacy_review='reviewed',held_out=True))
    for i,(target,*turns) in enumerate(ZH+EN):
        n=984001+i
        mode='au_chinese' if i<len(ZH) else 'en_advisor'
        cases.append(dict(challenge(n,mode,turns),held_out=True,group='independent'))
        if target:
            expected[str(n)]=target
    if (len(cases)!=40 or len(REVIEWED)+len(ZH)!=20 or len(EN)!=20
            or sum(len(c['turns'])>=2 for c in cases)<12):
        raise ValueError('Holdout coverage changed')
    return cases,expected
