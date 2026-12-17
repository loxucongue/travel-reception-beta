"""Side-by-side examples kept explicitly outside the Flash score."""
from pathlib import Path

from beta.config import digest
from scripts import advisor_offline_check as tools, advisor_offline_wire as wire
from scripts.advisor_quality_cycle import read, hashed, require
from scripts.advisor_validation import runtime, WORK
from scripts.advisor_validation_phone import mask


def verify(tool, trace, version, code):
    for item in (tool,trace):
        require(item.get('release')==version and item.get('runtime')==code
                and item.get('developer_selected') is True
                and item.get('provider_calls')==item.get('customer_sends')==0,
                'Unverified offline evidence')
    index={(step['case'],step['turn'],step['path']):step for step in trace['paths']}
    required={(cid,n,'selected') for cid,n in [(870,4),(1674,3),(1813,2),(1908,3),(91006,1)]}
    controls={(cid,n,'free_text') for cid,n in [(91006,1),(1674,3)]}
    require(len(index)==len(trace['paths']) and set(index)==required|controls,
            'Incomplete or repeated wire checks')
    require(all(index[key].get('unsupported_claim_still_possible') for key in controls),
            'Revisit the negative controls before publishing this comparison')
    require(index[1908,3,'selected']['invitation_withdrawn']
            and tool['sales']['refusal']['option_removed'] and not tool['sales']['refusal']['question_count']
            and tool['sales']['offer']['duplicate_prevented'] and tool['sales']['offer']['offer_count']==0
            and tool['sales']['offer']['question_count']==1, 'Contact proof missing')
    for number,turn,step in [(91006,1,'meal'),(870,4,'quote'),(1674,3,'timing'),(1813,2,'season')]:
        displayed=(tool['travel'] if step=='timing' else tool['products'])[step]
        record=index[number,turn,'selected']
        require(displayed['display']==record['display'] and set(displayed['evidence'])==set(record['fields']),
                'Execution proof does not match the last reply in the probe')
    work=tool['travel']['work']
    require(work['without_actions']==0 and work['with_actions']==len(work['clauses'])==2
            and work['state']=='pending','Check the promise comparison')


def assemble(version,code):
    here=WORK/'offline'/version[:12]/code[:12]
    p=here/('probe-'+hashed(Path(tools.__file__))[:12]+'.json')
    q=here/('wire-'+hashed(Path(wire.__file__))[:12]+'.json')
    tool,trace=read(p),read(q)
    verify(tool,trace,version,code)
    require(tool['source']==hashed(Path(tools.__file__)) and trace['source']==hashed(Path(wire.__file__)) and
            tool['source_hashes']=={str(i):hashed(tools.fixture(i)) for i in tools.ORIGINALS},
            'Sources changed after checking')
    pages=[]

    def page(cid,turn,name,issue,result,note,excerpt=None,kind='工具生成的局部答复'):
        row=tools.history(cid)[turn-1]
        if excerpt:
            require(excerpt in row['output'],'No exact customer-visible match')
        pages.append(dict(id=cid,turn=turn,label=name,guest=mask(row['input']),
                          original=mask(excerpt or row['output']),excerpt=bool(excerpt),
                          issue=issue,proof=mask(result),kind=kind,note=note))

    from scripts.advisor_offer_sequence import evidence_path, validate
    sequence=evidence_path(here)
    sale=tool['sales']['offer']
    validate(read(sequence),version,code,sale)
    page(870,5,'朋友还在考虑',
         '第 2 轮只是问要不要整理图片，系统就记成已邀请联系方式。到第 5 轮客人真要讨论时，顾问只说慢慢聊。',
         sale['display'],
         '连续重放 5 轮和中间 1 次跟进。到这里，模型可以看到已报过价、方便转发的示范和 LINE 选项。开发者指定等待，记录 0 次邀请。改为示例中的邀请，记录 1 次。Flash 自己会怎么选仍待验证。',
         kind='人工选择示例和渠道 · 未调用模型')
    meal=tool['products']['meal']
    page(91006,1,'餐费和订餐',
         '客人问的是中文团。顾问引用了另一条英文私人团的导游服务，还替客人判断不需要自己订餐。',
         meal['display'],
         '两条线路可以一起查。把英文私人团的答复用于中文团时，工具拒绝展示。原来的错误自由文字仍可通过。',
         '不過不用自己一餐一餐去訂喔～導遊可以給餐廳建議，當天照著行程走、想吃什麼再決定就好。')
    page(1674,3,'火车和当地五天',
         'Z21 是车次。实际到达时刻和行程首日还没确认，顾问就把五天说成刚好排得下。',
         tool['travel']['timing']['display'],
         '工具只引用客人说过的当地天数。完整回答还要处理证件和交通问题。若顾问仍自己写出原判断，程序不会改掉它。',
         '如果火車是8號到，市內那5天算是剛好、沒有多餘緩衝；再晚一天的話路線就要調整。')
    page(870,4,'报价和餐费',
         '两档参考价本身有依据。接下来的文字把费用另付扩展成需要客人自己准备餐食。',
         tool['products']['quote']['display'],
         '使用原查询条件，保留人数、团型、出发范围和币种。这里只核对报价和餐费，同行长者的顾虑仍需单独回应。',
         '對，團費不含正餐——午、晚餐要自己另外準備')
    work=tool['travel']['work']
    page(1674,13,'承诺与交接',
         '客人选了 WhatsApp，顾问在一句话里答应两件事。原来的操作没有把任何一项记为待办。',
         '\n'.join('待处理　'+q for q in work['clauses']),
         '用同一条原话，明确提交两件事就有两条待办。不提交仍是零条。审核人可以从留资前的原话补记。待办不代表已经联系或发过资料。',
         kind='后台待办演示 · 手动指定两段原话')
    page(1813,2,'包团日期',
         '客人问四人独立成团，顾问回答了人数条件，补充限制时没带上适用年份。',
         tool['products']['season']['display'],
         '只核对这一条线路当年的日期限制。实际独立团仍需另行核价，不能把这段话当成完整报价。',
         '這條線3月11日到4月30日不開放，1月、2月和12月以及過年這類假期也要另行確認。')
    page(1908,3,'客人要求停联',
         '这段实答正确。用客人原话检查拒绝记录有没有及时生效。',
         '同一轮剩余调用已不再提供邀联选项。\n即使再次请求，执行器也会拒绝。',
         '原实答随后没有主动打扰。这里检查原话对应的停联状态，不代表所有说法都一定会被理解。',
         kind='执行检查 · 没有向客人发送消息')
    return {'release':version,'runtime':code,'pages':pages,'checks':{'tool':hashed(p),'wire':hashed(q),'sequence':hashed(sequence)},
            'products':len(tool['coverage']['products']),'fields':tool['coverage']['localized_fields'],
            'negatives':tool['coverage']['negative_bindings']}


def overlay(parent):
    """Optional overlay, deliberately gated on the exact H3 release and checks."""
    from scripts.advisor_trial_delivery import prepare
    previous=read(WORK/'repair/h3/candidate.json')
    require(parent==previous['digest'],'Unexpected paid parent')
    current=prepare()
    require(current['trial_only'] and current['catalog']==previous['catalog'] and
            digest({k:v for k,v in current.items() if k!='digest'})==current['digest'],'Candidate mismatch')
    return assemble(current['digest'],runtime())
