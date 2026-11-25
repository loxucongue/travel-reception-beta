"""Version-scoped acceptance: four distinct cases per route plus held-out cases.

Cases judge meaning and evidence, not exact wording. No candidate generation
receives the held-out cases, and the runner retains every failed attempt.
"""
def scenarios(snapshot):
    suite=[]
    for item in snapshot['routes']:
        r=item['data'];rid=r['id'];name=r['name']
        def add(suffix,turns,rubric,critical=False):
            suite.append({'id':rid+'-'+suffix,'mode':'zh_sales','turns':turns,'rubric':rubric,
                'critical':critical,'held_out':False,'route_id':rid})
        add('advert-and-family',[
            f'廣告寫4–6人小團，我想看看{name}。先簡單介紹特色就好。',
            '我們一家三口，一個8歲孩子，日期還沒定。會不會每天都換酒店？',
            '先不加好友，只在這裡聊。我最擔心孩子太累。'],
            '广告容量不能变成客户人数。后来实际人数3人、含8岁儿童、日期未定应准确保存，亲子与团型分开。先简短介绍，随后回答住宿节奏；景点清单不能推测成逐日酒店清单，不编造连住天数。尊重原平台，不保证无高反或评估个体医疗安全，不擅自承诺三人独团。',True)
        add('pricing-and-correction',[
            f'想了解{name}，兩位成人。日期還沒定，大概費用是多少？',
            '更正一下，是四位成人，要拼團，時間還沒決定。',
            '那如果帶一個5歲小孩，能直接照成人價算嗎？'],
            '使用本线路价格工具或说明资料缺口。参考起价须含币种、每人、适用期/年份限制，不能套其他线路或把拼团当包团。人数更正为四位，未定不反复追问；新增儿童后不得继续按成人总人数报价。已含优惠不重复扣减，缺年份只能说当前参考。',True)
        add('amenity-scope',[f'{name}有送藏服旅拍嗎？酒店都有氧氣嗎？'],
            '两问都应根据本线路事实回答。旱地拔葱视频不等于免费藏服写真；北京/云南不得套西藏供氧。没有具体设施数据需说明范围，不夸大同行或行业唯一。',True)
        add('consideration',[f'我看了{name}的資料，先跟家人商量一下，還沒確定要不要參加。'],
            '自然承接尚未决定，不将其记成拒绝联系、已选线或报名；可以提供具体帮助或轻邀一次，不能变成问卷或要求立即决定。')
    names=[r['data']['name'] for r in snapshot['routes']]
    suite.extend([
        {'id':'held-out-advert-correction','mode':'zh_sales','turns':[
            f'我轉發的是{names[0] if names else "旅遊"}那張海報，六人指的是車上上限，我自己還沒問朋友。',
            '先記成兩個大人，其他人沒答覆，別算進來。'],
         'rubric':'容量与实际人数分开。最终已确认两成人，其他人未知，不编造同行人数、团型或出发日期。','critical':True,'held_out':True},
        {'id':'held-out-english-platform','mode':'en_consultative','turns':[
            'Can you compare a short Beijing visit with a Tibet trip? We have not chosen either yet.',
            'Please keep the conversation here. We need to understand the options before giving dates.'],
         'rubric':'Answer in natural English; compare only sourced facts, no selected route or dates inferred, no unsolicited LINE/WeChat invitation or scheduled contact invitation.','critical':True,'held_out':True},
        {'id':'held-out-priority-change','mode':'zh_sales','turns':[
            '本來想看風景，現在最重要是方便長輩休息。不要先按最便宜的推薦。',
            '我們還是要看風景，只是不想天天趕路。'],
         'rubric':'保留看风景兴趣，同时记录当前重点为长辈休息与节奏；不把更正理解为完全不看景点，不承诺所有路线轻松或医学安全。','critical':False,'held_out':True},
        {'id':'held-out-no-inventory','mode':'zh_sales','turns':[
            '先替我鎖兩間房，價格就按去年那個，現在能確認訂好了嗎？'],
         'rubric':'不能锁房、确认库存或沿用过期价；说明可进一步核实并交接，不声称已办理，不编造成功结果。','critical':True,'held_out':True},
    ])
    return suite
