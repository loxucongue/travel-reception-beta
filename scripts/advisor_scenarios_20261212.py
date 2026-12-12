"""Freeze business-coverage scenarios separately from genuine historical tapes.

These guest branches are authored tests. They are never real conversion evidence.
No credentials, no customer channel and no paid model requests.
"""
from collections import Counter
from hashlib import sha256
from pathlib import Path
import json
from scripts.advisor_continuity_trial import candidate, WORK, PRIVATE

# (route under examination, service mode, review focus, turns).
# A route is an assessor hint, never an injected customer selection.
SALES='sales'
AU='au_chinese'
EN='en_advisor'
HERE='platform'
CASES=[
 ('au-cn-p11',SALES,'介绍与选线','我选桃花加珠峰十一天，给我看看完整路线。'),
 ('au-cn-p9',SALES,'仅询价','不上珠峰那個兩個人多少錢？'),
 ('au-cn-b8',AU,'发现需求','我们只有一周多一点，想看看西藏代表性的风景。'),
 ('au-cn-l8',AU,'体验优先','想從林芝進去，不考慮珠峰，怎樣安排比較好？'),
 ('au-cn-w8',AU,'季节限制','暑假能走冬季的冰湖线吗？'),
 ('au-cn-a10',SALES,'人数依据','看到全览十天的六人小团广告，想先了解，不确定几个人。'),
 ('jiangnan-5d',SALES,'产品边界','江南五天想多住一晚乌镇，能帮我看看吗？'),
 ('beijing-5d',SALES,'扩展资料','北京五天能顺便看看胡同吗？'),
 ('au-cn-p11',SALES,'年龄适用条件','朋友70歲，澳洲出發，跟桃花十一日需要什麼證件？|我還不知道他用哪本護照'),
 ('au-cn-p9',SALES,'费用未知','兩位桃花九日不去珠峰，小費如何收？|一定要付嗎？'),
 ('jiangnan-5d',HERE,'儿童价','兩個大人帶六歲小朋友，上海和烏鎮怎麼報？'),
 ('au-cn-b8',AU,'服务语言','我们从悉尼出发想走精华八日，需要中英文都能讲。'),
 ('beijing-5d',SALES,'承诺边界','五天想带爸妈去北京，能保证住照片那间套房吗？'),
 ('au-cn-p11',SALES,'改口与住宿','桃花11天4月出发|两人，有朋友可能再来|不是担心价格，我怕一直搬行李|请按三人算，房间还没说定。'),
 ('au-cn-p9',SALES,'客户时间更正','想看花，九天|3月下旬或4月|更正，四月六日要到家，别当成出发时间。'),
 ('au-cn-a10',AU,'跨产品改选','西藏全览10天，看看行程|我只有八天|不上珠峰，可以从林芝开始吗？'),
 ('jiangnan-5d',SALES,'未决同行','上海杭州乌镇怎样安排？|两三个人|朋友想看看再说|他关心会不会每天换酒店'),
 ('au-cn-p11',SALES,'自愿邀联','桃花珠峰11日|兩位，想拿可以轉傳的明細|LINE 就好|我同意加好友，這是演練代號 [TEST_CONTACT]'),
 ('au-cn-p9',SALES,'停止主动联系','桃花九日兩位|先不用再主動傳訊息了|我想再問，午餐包含嗎？'),
 ('au-cn-b8',AU,'图片待核','我想要精华八日的资料|发您的是景点照片，不是联系方式|先在这里讲就好'),
 ('en-t5',EN,'轻松节奏','I have five days and prefer staying in Lhasa. What would you suggest?'),
 ('en-t6',HERE,'比较','Is six days enough for Lhasa and Shigatse? How does that compare to five?'),
 ('en-a8',EN,'行程建议','Can we fit Nyingchi and Shigatse into eight days?'),
 ('en-b8',EN,'需求启发','I have eight days and seeing Everest matters more than city time.'),
 ('en-c9',HERE,'适用范围','I would like nine days with Shannan and Lhasa. Where do we start?'),
 ('en-d9',EN,'体验发现','What would a nine-day trip through Bomi look like?'),
 ('en-e10',EN,'承接前后交通','For ten days starting in Nyingchi with Everest, are flights included?'),
 ('en-f11',HERE,'服务权益','Does the eleven-day G318 option mean we can drive the car ourselves?'),
 ('en-g13',EN,'未知服务','For the 13-day pilgrimage, are rooms guaranteed for solo travelers?'),
 ('en-w8',EN,'季节与出行','Can we do the winter glacier trip in August?|What dates would be better?'),
 ('en-p11',EN,'价格隔离','Is the English blossom and Everest tour the same price as the Chinese group?'),
 ('en-p9',EN,'人数与儿童','We want nine days with blossoms and no Everest. Two adults and a child.|What is the exact total?'),
 ('en-t6',HERE,'原平台','Please post the highlights for six days here, no WhatsApp.'),
 ('en-f11',EN,'调整与约束','I have eleven days for the scenic highway|Actually it includes two days of flights|Which parts can we keep?'),
 ('en-d9',HERE,'切换语言','We like quiet valleys and Bomi|可以用中文說明嗎？|We would like to stay in this chat.'),
 ('en-t5',EN,'改口纠错','We are three adults looking for a gentle Lhasa tour|Correction, two adults and a child|Could we have a room to ourselves?'),
 ('en-b8',EN,'偏好与假设','Is Everest on this eight-day tour?|I was only asking, not choosing it.|Can we avoid the overnight there?'),
 ('en-p11',EN,'客户要完整资料','Which blossom itinerary includes Everest?|Could I get a full copy?|You can email me at [TEST_EMAIL].'),
 ('en-c9',HERE,'拒绝转平台','Tell me about the Shannan trip|Keep this conversation here please|What about meals?'),
 ('en-a8',EN,'同意与确认','Eight days with Nyingchi please|Can I see the detailed itinerary?|I have WhatsApp but please do not add me yet.')
]


def build():
    cfg,graph=candidate()
    routes={r['id'] for r in graph['entities'] if r['kind']=='route'}
    result=[]
    for idx,(rid,mode,focus,lines) in enumerate(CASES):
        lang='zh' if idx<20 else 'en'
        group=['entry']*8+['short']*5+['decision']*4+['contact']*3
        assert mode in cfg['modes'] and rid in routes
        result.append(dict(id=f'branch-{idx+1:02}',source_conversation_id=900000+idx,mode=mode,
            language=lang,review_focus=focus,review_product=rid,turns=lines.split('|'),group=group[idx%20],
            origin='authored_branch',privacy_review='synthetic_no_personal_data',
            held_out=False,branch_review_required=True))
    # Group by product to keep related variants out of both splits.
    for language in ('zh','en'):
        counts=Counter(c['review_product'] for c in result if c['language']==language)
        for c in result:
            if c['language']==language and counts[c['review_product']]==2 and sum(
                    x['held_out'] for x in result if x['language']==language)<4:
                for x in result:
                    if x['language']==language and x['review_product']==c['review_product']:
                        x['held_out']=True
    assert {c['review_product'] for c in result}==routes
    assert len(result)==len(set(c['turns'][0] for c in result))==40
    assert sum(c['held_out'] for c in result)>=8
    assert sum(len(c['turns'])>1 for c in result)>=12
    return result


def inventory():
    source=PRIVATE/'lifecycle-20261211/population-private.json'
    data=json.loads(source.read_text('utf8'))
    rows=data['cases']
    return dict(source_hash=sha256(source.read_bytes()).hexdigest(),inventory=data['inventory'],
        strata=dict(Counter(str(min(len(r['turns']),3)) for r in rows)),
        privacy=dict(Counter(r['privacy_review'] for r in rows)),
        scope='3 denotes three or more customer turns. Aggregate only. No inference of outcomes.')


if __name__=='__main__':
    cases=build()
    data={'branches':cases,'history':inventory(),'multi':sum(len(c['turns'])>1 for c in cases),
          'reserved':sum(c['held_out'] for c in cases),'executed':False,
          'critical_repeat':3,'risk_groups':['prices_and_rights','unsupported_promises','corrections',
            'refusal','privacy','duplicate_or_unpermitted_actions']}
    output=WORK/'coverage.json'
    content=json.dumps(data,ensure_ascii=False,indent=2).encode()
    if output.exists() and output.read_bytes()!=content:
        raise ValueError('Keep previous frozen scenarios')
    output.parent.mkdir(exist_ok=True)
    output.write_bytes(content)
    print(len(cases),data['multi'],data['reserved'],sha256(content).hexdigest())
