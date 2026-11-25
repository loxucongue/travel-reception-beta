"""Business-readable report derived from saved evidence; missing checks stay pending."""
import json,html,statistics,sqlite3,subprocess
from pathlib import Path
from datetime import datetime
def load(path,default=None):
    p=Path(path);return json.loads(p.read_text(encoding='utf-8-sig')) if p.exists() else default
def esc(x):return html.escape(str(x))
def table(headers,rows):return '<table><thead><tr>'+''.join('<th>'+esc(x)+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in row)+'</tr>' for row in rows)+'</tbody></table>'
catalog=load('seed/catalog-separated.json');materials=load('seed/materials.json')
parts=['''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>旅游接待 Beta · 全线路设计与验收</title><style>body{font:16px/1.7 system-ui;max-width:1120px;margin:auto;padding:32px;color:#18343b;background:#f5f8f7}h1,h2{line-height:1.3}h2{margin-top:48px}table{width:100%;border-collapse:collapse;background:white;margin:18px 0}td,th{padding:12px;border:1px solid #cbdad7;text-align:left;vertical-align:top}th{background:#e0eeea}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;background:white;padding:16px}details{border:1px solid #cbdad7;padding:12px;margin:10px 0}.notice{border-left:5px solid #ae6318;padding:16px;background:#fff1df}a{color:#006c66}.scroll{overflow:auto}body{overflow-wrap:anywhere}@media(max-width:650px){body{padding:16px}table{display:block;overflow-x:auto}}</style><h1>旅游接待 Beta：全线路设计与验收</h1>''']
parts.append('<p>生成时间：'+esc(datetime.now().isoformat(timespec='seconds'))+'。代码：'+esc(subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip())+'</p>')
parts.append('''<div class="notice">这是独立演练版本，不连接真实客户发送。资料导入、程序运行、模型回答质量、业务批准分别验收；导入成功不等于每条事实已审核，模型自评不等于人工认可。出现关键错误时，正式发布门槛继续关闭。</div>
<p><a href="https://www.travlegu.com/__reception_beta/">打开 Beta 后台</a> · <a href="beta-architecture.html">交互架构与流程图</a> · <a href="beta-architecture-receipt.json">图形验收记录</a></p>
<h2>为什么这样分层</h2>''')
parts.append(table(['层级','保存/负责什么','这样设计的理由'],[
['客户','身份、联系方式及同意范围；关联多次旅行需求和会话','同一客户可以有不同旅行计划，不把上一趟人数、偏好自动带入下一趟。评测不复制真实客户联系方式。'],
['旅行需求','优先需求、目的地、时间、真实人数、同行构成、团型、预算、兴趣、顾虑、需澄清项及原话依据','亲子游是同行构成，拼团/独团是服务方式，彼此独立。未知、明确未定、拒答和推测不混算。最新明确更正带版本更新。'],
['线路','事实、介绍模块、逐日活动、注意事项、待核对问题、素材/价格/场景引用、来源哈希','产品事实不夹带全局接待指令。活动顺序不自动等于逐晚酒店或交通时长。旧原文完整保留用于追溯。'],
['价格与素材','有适用范围的价格条目；内容哈希去重的素材文件；案例独立版本','不能用同样8天的另一条线路代替事实。库存和未批准价格不由语言模型补全。修改案例无需重写线路大段提示词。'],
['配置版本','身份、语言和接待目标、技能、工具权限、预算/时间限制与所绑定资料及模型设置','草稿可改，编译版本固定。关闭能力同时移除工具及依赖技能，避免页面设置与执行规则不一致。'],
['执行与后台','请求幂等、权限、版本、任务租约、取消、审计；两个交互名额和一个后台名额','把机械可靠性留给程序。后台摘要不能覆盖更新的原话，学习任务不抢走接待两个名额。'],
]))
parts.append('''<h2>一轮接待如何运转</h2><ol><li>客户在演练后台发消息，保存原始事件及当前版本，旧的未执行计划失效。</li><li>主模型读取近期完整对话、带来源的需求、可重建摘要和查过的资料；先理解当前问题，自主决定是否查资料、澄清、推荐或等待。</li><li>按需调用线路目录、产品检索、分段读取、价格计算、日期核对、素材选择、需求更新和参考组合工具。正常业务缺项以工具结果返回，模型继续承接，不统一变成转人工故障。</li><li>工具执行器核对范围、参数、版本和幂等。每次工具结果与实际动作留痕；不要求模型填写巨大的意图分类表。</li><li>对客文字和工具进度流式展示。工具轮次中的可见文字与最终答案一起保存；模型内部完整推理不入库或展示。</li><li>关键需求更新随本轮保存，较慢摘要在后台处理。后台结果带源事件版本，过期结果不覆盖新更正。</li></ol>
<p>当前规划能力能核对完整线路组合天数，以及已批准模块组合；缺跨城交通依据、可裁剪方案、库存时明确待确认。尚不具备任意跨城市可售行程的自动设计和预订能力。</p>
<p>检索首版采用产品范围过滤、中文二元词与英文词匹配，再由主模型判断资料用途；尚未启用向量检索或PostgreSQL全文索引。数据库保存经过结构校验、带版本的业务文档和任务，文件单独按哈希存储。此实现适合当前9条线路的演练，不把它描述成大规模语义检索系统。</p>
<h2>运营标注怎样产生改进</h2><p>业务标注 → 冻结当时会话/需求/资料/工具 → 学习 Agent 归因 → 生成候选及换说法/反例 → 原案例与保留集评测 → 人工审核 → 新版本发布。事实纠正可以指定替代的旧事实，旧文保留追溯；同一旧事实被两个候选冲突替代时拒绝编译。沟通经验按范围复用；记忆或执行缺陷形成开发任务。学习 Agent 没有改价、修改权限、执行代码或自行发布的能力。</p>
<p>本期学习是知识、案例和技能的数据版本更新，不是训练模型权重。人工审核仍需判断候选是否删掉了原事实中仍有用的部分；自动生成的“有来源”不代表内容已被业务确认。</p>
<h2>旧资料迁移范围</h2>''')
rows=[]
for r in catalog['routes']:
    rows.append([r['name'],len(r['facts']),len(r['modules']),len(r['scenarios']),len(r['offer_ids']),len(r['material_ids']),len(r.get('itinerary_days',[])),len(r.get('unresolved',[]))])
parts.append('<div class="scroll">'+table(['线路','事实','模块','案例','价格','素材引用','结构化日程','待核对'],rows)+'</div>')
parts.append('<p>素材共'+str(len(materials))+'项引用、'+str(len({m['sha256'] for m in materials}))+'份唯一文件，已校验'+str(sum(m['available'] for m in materials))+'项。原始发布文件和来源哈希保留；不迁移真实待发任务，不重放历史消息。上海没有最新启用产品资料，作为资料缺口处理，未虚构产品、价格或酒店。</p>')
parts.append('''<p>资料完整保留与结构化覆盖率不同：少数线路有明确D1/D2编号可转换，其他路线仍以原始事实及模块提供，住宿城市/酒店/车程缺证据时为未知。北京价格按原表2026/2027；云南无明确年份，限当前参考。特殊团期、儿童及个别组合仍需复核，不能把价格条目数理解为所有可能报价都已覆盖。</p>
<h2>与参考项目的关系</h2><p>参考 <a href="https://github.com/anthropics/commerce-agents">anthropics/commerce-agents</a> 的角色、技能、工具、执行器分离，接待与运营学习分开运行；技能先给目录、按需读取，长期摘要放回复之后。没有把多智能体讨论当作每轮必经流程。</p><p>本项目补齐独立PostgreSQL、来源和版本、持久化任务、鉴权分权、发布审核、预算与评测。当前本地只读资料工具仍按调用顺序执行，未照搬其全部提前执行/并行优化；没有性能证据前不承诺同等速度。未取得Claude调用凭据，因此Claude标记未测，不作优劣结论。</p>
<h2>真实模型全线路评测</h2><p>同一冻结资料、同一评审模型比较Flash和Pro。每模型40个独立场景，含多轮与保留案例。Flash关键场景重复3次；Pro在预算内先做同题单轮对照，未完成三次重复时不视为完整验收。下列为模型评审结果，需结合人工抽查；未完成的模型不计算完整通过率。</p>''')
comparisons=[];details=[]
route_scores=[]
for model in ('flash','pro'):
    record=load('output/all-route-acceptance/'+model+'.json') or load('output/all-route-acceptance/'+model+'-partial.json')
    if not record:comparisons.append([model,'未完成','—','—','—','—','—']);continue
    data=record['data'];cases=data['cases'];times=[];first=[];activity=[];tool=[]
    for case in cases:
        for turn in case['dialogue']:
            metric=turn.get('metrics',{})
            if case['repeat']==0:
                times.append(metric.get('total_seconds',0))
                if metric.get('first_visible_seconds') is not None:first.append(metric['first_visible_seconds'])
                if metric.get('first_activity_seconds') is not None:activity.append(metric['first_activity_seconds'])
            tool.extend(turn.get('tool_evidence',[]))
        verdict=case.get('model_assessment') or {}
        details.append('<details><summary>'+esc(model+' · '+case['case_id']+' · 第'+str(case['repeat']+1)+'次 · '+('可接受' if verdict.get('acceptable') and not case['failure'] else '未通过'))+'</summary><pre>'+esc(json.dumps({'dialogue':[{k:v for k,v in t.items() if k in ('input','output','metrics')} for t in case['dialogue']],'failure':case['failure'],'assessment':verdict},ensure_ascii=False,indent=2))+'</pre></details>')
    executed={c['case_id'] for c in cases if c.get('dialogue')}
    paired=[c for c in cases if c['repeat']==0]
    paired_pass=sum(bool(c.get('model_assessment',{}).get('acceptable') and not c.get('failure')) for c in paired if c.get('model_assessment'))
    repeat_label='关键三次已执行' if data.get('complete_suite') else ('仅首遍' if data.get('critical_repeats')==1 else '重复验证未完成')
    comparisons.append([model+' / '+repeat_label,f"实际取得回复{len(executed)}/{data['independent_scenarios']}场景，记录{len(cases)}次",f"同题首遍{paired_pass}/{len(paired)}；已记录轮次{data['acceptance_rate']:.1%}",data['critical_failures'],f"{statistics.median(activity):.1f}s" if activity else '无',f"{statistics.median(first):.1f}s" if first else '无',f"{statistics.median(times):.1f}s" if times else '无'])
    for route in catalog['routes']:
        subset=[c for c in paired if c['case_id'].startswith(route['id']+'-')]
        route_scores.append([model,route['name'],len(subset),sum(bool((c.get('model_assessment') or {}).get('acceptable') and not c.get('failure')) for c in subset),sum(bool(c.get('failure')) for c in subset)])
parts.append(table(['模型','完成量','模型评审可接受率','关键失败/运行失败','首个进度中位数','首字中位数','完整答复中位数'],comparisons))
parts.append('<p>横向比较使用双方同题首遍，避免把Flash的重复次数混进Pro分母。首字是首个对客文字，不是“正在查资料”的进度事件。复杂多工具问题与简单早餐问题的耗时不可混为同一性能结论。</p>')
parts.append(table(['模型','线路','首遍场景','自动评为可接受','运行/评审失败'],route_scores))
parts.append('<p>模型选择结论：当前没有证据支持换成更昂贵的Pro就能整体改善接待。暂保留Flash作为演练默认，正式接待仍受质量门槛限制。这里比较的是本次接入端点返回的模型标识及配置，并未测试Claude或其他未授权模型。</p>')
audit=load('private/engineering-case-audit.json',[])
parts.append('<h3>工程抽查：没有改写模型原评分</h3>'+table(['模型 / 案例','抽查意见'],[[a['model']+' / '+a['case_id'],a['note']] for a in audit]))
parts.append('''<p>人工抽查已发现：部分回复偏长；按景点顺序推测住宿节奏；儿童价格工具返回未确认后仍推算金额；日期明确未定后再次追问。评审模型自身也有误判，例如把附条件介绍误说成已经确认客户人数，因此不能直接把自动分数作为业务结论。最终正式发布必须结合原话、工具结果和真实动作逐项复核。</p>
<h2>工程、部署及负载证据</h2>''')
evidence=load('private/all-route-final-evidence.json',{'status':'最终部署和30分钟负载验收尚未完成'})
parts.append('<pre>'+esc(json.dumps(evidence,ensure_ascii=False,indent=2))+'</pre>')
parts.append('''<h2>业务怎样使用与维护</h2><ol><li>在“业务数据”分别维护客户、旅行需求、线路、素材、价格和场景。每个对象有版本和来源，修改草稿不会偷偷影响已有会话。</li><li>在“配置版本”选接待模式、线路及能力，编译得到固定快照。当前待审核资料只能生成演练版本。</li><li>在“演练”创建对话，查看工具依据与需求记忆。发现问题就标注具体回复、原因、期望和适用线路。</li><li>在“运营学习”查看候选及自动前后评测；执行缺陷进入开发任务，不能用一条新话术掩盖。</li><li>在“评测结果”逐例复核完整原话。人工修改评审结论保留原评分和审计理由，不能把缺失答复或运行失败直接改为通过。</li><li>达到完整评测、关键错误为零、可接受率门槛后，由审核人批准候选和版本；回退使用旧快照，不删除新产生的会话记录。</li></ol><p>当前维护界面包含分类列表、素材预览、范围选择、版本审核与结构化JSON编辑。它可用于技术与业务联合整理，尚不是全部字段都配有专门表单的低门槛编辑器；客户当前重点和兴趣等也依赖模型主动提交，仍可能漏记。</p>
<h2>目前仍阻碍正式接待的项目</h2>''')
parts.append(table(['问题','本轮证据与边界','下一步处理方式'],[
['住宿节奏与儿童费用','模型有时根据景点顺序推测酒店连住，或把缺少儿童价解释成照成人价。已有工具拦截不代表自由文字一定正确。','业务确认逐晚住宿及儿童适用条件；将信息缺口显式保留，并对完整回复与工具事实复核，不为单句加关键词。'],
['旧资料冲突','不同发布包仍有赠送旅拍、年份和特殊日期口径差异。原始文件已保留，但导入不是批准。','在产品范围内确认有效事实，明确替代旧事实；未经确认继续处于候选状态。'],
['销售节奏及记忆','仍有回复偏长、日期未定后重问、重要需求漏写；更贵的模型也没有消除问题。','业务标注少量代表性完整对话，围绕信息使用和动作接口测试，避免机械追加禁止句。'],
['评审可靠性','自动评审既会误报，也会在解释称关键错误时把critical字段判为false。','使用新增逐例人工复核；自动分数只作筛选，不能自动发布。'],
['覆盖边界','全部9条启用线路已迁移；上海无批准产品、任意跨城可售规划、实际渠道送达和成交提升未验收。','先完成现有线路审核与演练质量门槛，再单独开展真实渠道和新产品试点。'],
]))
learning=load('private/scoped-learning-acceptance.json',[])
parts.append(table(['标注测试','实际归因','变更类型','状态'],[[c['expected_category'],c.get('candidate',{}).get('data',{}).get('proposal',{}).get('category',c.get('failure','未知')),c.get('candidate',{}).get('data',{}).get('proposal',{}).get('change_type','—'),c.get('candidate',{}).get('data',{}).get('status','未完成')] for c in learning]))
parts.append('<p>这些标注路径测试使用明确标记的合成坏例，证明分类、范围和候选生成流程；不能代替实际业务学习效果验收。早期真实失败案例的学习前后对照保存在此前报告，未据此自动批准新版本。</p>')
previous_learning=load('private/learning-comparison.json',{})
if previous_learning:
    parts.append('<h3>学习前后实际回复：候选不等于改进成功</h3><p>以下是早期北京候选版本的5组真实模型对照，不是本次全线路最终配置的成绩。候选开始提供参考内容，但仍有多项追问、重复介绍，并补出未充分核实的逐日安排；没有批准发布。它说明自动生成候选与测试流程可以运行，不能证明学习后必然更好。</p>')
    for row in previous_learning.get('comparisons',[]):
        parts.append('<details><summary>早期学习对照 · '+esc(row['case']['kind'])+'</summary>'+table(['阶段','客户原话','实际回答'],[[label,t['input'],t.get('reply',t.get('failure','无回答'))] for label in ('before','after') for t in row['versions'][label]])+'</details>')
with sqlite3.connect('private/real-acceptance.db') as db:
    row=db.execute("select payload from records where id='model-budget'").fetchone();budget=json.loads(row[0])
allocation=load('private/budget-allocation.json',{})
parts.append('<p>本地账本计费及保守预留：¥'+str(round(budget['reserved_cny'],4))+' / ¥'+str(budget['limit_cny'])+'。服务器子额度¥'+str(allocation.get('server_cap_cny','待核对'))+'，合计授权¥'+str(allocation.get('approved_total_cny','待核对'))+'；重新分配子额度未增加总授权。费用不确定的调用保留预留，不当作免费。具体最终费用以结算记录为准。</p>')
parts.append('<h2>逐轮原文</h2><p>以下都是隔离演练，不是向真实客户发送的消息。</p>'+''.join(details)+'</html>')
Path('docs/all-route-design-and-acceptance.html').write_text(''.join(parts),encoding='utf8')
print('Saved docs/all-route-design-and-acceptance.html')
