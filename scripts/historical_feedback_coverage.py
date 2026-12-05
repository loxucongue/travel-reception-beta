"""Audit a frozen feedback register; this file is never a runtime rule source."""
import hashlib
import html
import json
from collections import Counter
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'docs/business-feedback-20261129/feedback-register.json'
DEST=ROOT/'docs/flash-hardening-20261205'
SHA='63fe85c2118097879471a721058929c82bcb6e9077cb5d65a91d9041b0d37415'


def build():
    raw=SOURCE.read_bytes()
    assert hashlib.sha256(raw).hexdigest()==SHA,'Feedback changed: repeat review'
    source=json.loads(raw)
    decisions={}
    def group(ids,layer,status,code,tests,acceptance):
        for n in ids:
            key=f'F{n:03}'
            assert key not in decisions
            decisions[key]={'layer':layer,'status':status,'implementation':code,
                'mechanism_tests':tests,'remaining_acceptance':acceptance,
                'configuration_links':[], 'effect_acceptance':'未逐例验收'}
    group([1,5,7,13,25,39,78,88],'接待技能','已有方法，待效果验证',
        ['beta/catalog_release.py','beta/catalog_runtime.py'],['tests/test_active_methods.py'],
        '完整对话检查推进时机、已知信息与客户限制；截图缺失不猜原答。不得用问句数量或固定用词判断效果。')
    group([2,8,16,38,40,62,89,97,101,106,107,112],'技能、调度、素材','程序部分覆盖，政策待分场景核对',
        ['beta/followup_schedule.py','beta/followups.py','beta/config.py'],
        ['tests/test_followup_schedule.py','tests/test_followup_horizon.py','tests/test_followup.py'],
        '验证模型选择时机及材料、新消息取消、原平台模式和拒联；有调度工具不等于已自动履行业务约定。')
    group([3,12,18,56,63,73,87,98,110,118,127],'模式、联系方法、沟通状态','部分覆盖，待效果验证',
        ['beta/catalog_release.py','beta/communication.py','beta/catalog_actions.py'],
        ['tests/test_communication.py','tests/test_communication_contract.py','tests/test_service_mode_context.py'],
        '在完整介绍、答疑、考虑与拒联的连续对话中，检查是否提供真实价值并恰当邀联；渠道偏好和可用联系方式不能等同于已添加。')
    group([117],'渠道资料、方法与状态','资料与方法已迁移，待真实效果验证',
        ['scripts/lifecycle_knowledge.py','docs/flash-hardening-20261205/contact-method-review.json','beta/communication.py'],
        ['tests/test_contact_method_migration.py','tests/test_communication.py'],
        '原始ID不等于可用联系方式；模型须区分本人提供、他人举例、问题及拒联。模拟状态写入通过不证明语义理解正确，真实Flash多轮待测。')
    group([4,17,21,24,31,58,61,66,80,81,96,100,109,116,119,125,126,128,130,137],
        '产品事实、条件、来源','资料有结构，具体事实待逐项核对',
        ['scripts/lifecycle_catalog.py','scripts/lifecycle_knowledge.py','beta/catalog_service.py'],
        ['tests/test_product_evidence.py','tests/test_lifecycle_knowledge.py','tests/test_operating_dates.py'],
        '按相关产品、日期、供应商核对实际记录、来源与展示，再检查最终回答；测试用批准不等于生产业务认可。')
    group([6,9,19,20,49,55,68,76,77,82,91,108,139],'报价计算、适用条件、表达','程序部分覆盖，待效果验证',
        ['beta/pricing.py','beta/catalog_service.py','scripts/lifecycle_price_rules.py'],
        ['tests/test_price_calculation.py','tests/test_quote_window.py','tests/test_reference_prices.py'],
        '按真实人数范围、团型、日期与单位计算，最终回答不扩大确定性；简洁不能省略会改变价格的必要条件。')
    group([10,15,30,86,93],'身份配置、执行记录','身份口径待收敛',
        ['beta/catalog_release.py','beta/context.py'],['tests/test_source_context.py'],
        '确认团队身份，已开场不重复；不能伪称同一真人或否认自动化。实际顾问身份保留审计。')
    group([11],'优惠事实','未确认设想，不纳入有效政策',
        ['beta/pricing.py'],['tests/test_quote_window.py'],
        '不得每天滚动制造活动截止日；只按有来源且有效的价格方案。')
    group([14,27,34,42,52,65,70,104,114,122,123],'上下文、客户事实、实际事件','程序部分覆盖，待效果验证',
        ['beta/catalog_runtime.py','beta/context.py','beta/human_control.py'],
        ['tests/test_source_context.py','tests/test_context_projection.py','tests/test_introduction.py','tests/test_human_control.py'],
        '多轮检查来源角色、纠正、原话、已展示记录与推荐/选择差别；表情、广告或AI旧话不直接变成客户事实。')
    group([22,45,50,60,72,74,102],'人工协作、权限、沟通状态','部分覆盖，仍有不同操作语义',
        ['beta/human_control.py','beta/communication.py','beta/execution_guard.py','frontend/src/AdvisorControls.tsx'],
        ['tests/test_human_control.py','tests/test_handoff_reply.py','tests/test_communication.py'],
        '分别验证完整接管、单次跟进、明确恢复、留资未接管；不能把顾问消息或联系方式统统当作相同状态。')
    group([23,32,37,43,53,83,120],'素材目录、事实范围、展示','素材已迁移，内容关联待核对',
        ['beta/catalog_service.py','beta/catalog_execution.py','scripts/lifecycle_catalog.py'],
        ['tests/test_introduction_migration.py','tests/test_source_presentation.py'],
        '确认图片本身、地点、季节、房型和产品关联；存储哈希正确不能证明图片语义或宣传准确。')
    group([26,33,46,59,67,71,92,141],'表达方法、相关事实','已有方法，待效果验证',
        ['beta/catalog_release.py','beta/catalog_runtime.py'],['tests/test_active_methods.py'],
        '按问题组织完整短段，不机械切句；已知事实正常陈述，避免过度纠错与无依据名额承诺。')
    group([28,35,36,41,47,51,75,85,90,121,133,136,138],'发现、比较、适用日期','通用能力具备，具体推荐政策待核对',
        ['beta/catalog_service.py','beta/catalog_release.py','beta/catalog_actions.py'],
        ['tests/test_itinerary_comparison.py','tests/test_operating_dates.py','tests/test_experience_candidates.py'],
        '未知需求先给少量有依据方向；明确限制优先；实际检查共有和差异，不把推荐写成客户已选。')
    group([29],'运营标注与学习','程序流程具备，真实改进效果未闭环',
        ['beta/learning.py','beta/annotation_replay.py','beta/evaluation.py'],
        ['tests/test_catalog_learning.py','tests/test_candidate_revision.py','tests/test_annotation_replay.py'],
        '事实纠正、方法改进、记忆缺陷分别走正确路径；真实Flash候选生成、复测、审核、回退仍需完成。')
    group([44,115],'日期计算、办理条件','日期计算具备，业务期限需核对',
        ['beta/catalog_actions.py','beta/catalog_service.py'],
        ['tests/test_calendar_arithmetic.py','tests/test_quote_window.py'],
        '月份是区间，不以第一天代表整月；办理提前期由产品条件提供，模型解释计算结果。')
    group([48,94,103,111,124,132,140,142],'产品价值与顾虑方法','事实和表达需分别验收',
        ['beta/catalog_release.py','beta/catalog_service.py'],
        ['tests/test_product_evidence.py','tests/test_focused_catalog_read.py'],
        '先承接具体顾虑，说明当前产品有据优势与取舍；不推断同行低价原因、医疗效果或独家资质。')
    group([54,57,84,134],'有序介绍、素材与执行','程序具备，场景待效果验证',
        ['beta/catalog_execution.py','beta/catalog_runtime.py'],
        ['tests/test_introduction.py','tests/test_source_presentation.py'],
        '核对实际展示及进度，不以说了已发送代替交付；只询价不强制整套介绍。PDF制作不在本批承诺。')
    group([64,113],'业务正向案例','只保留可确认的评价',[],[],
        '截图不可读，不能生成虚假的成功标准答案；将有据且相关的发挥作为评测方向。')
    group([69,99,131],'行程规划、交通、产品承接条件','能力部分具备，资料不足项待补',
        ['beta/catalog_service.py','beta/catalog_execution.py'],
        ['tests/test_module_details.py','tests/test_catalog_lifecycle.py'],
        '总假期包括有依据的进出交通，局部修改复查衔接；模块存在不等于可独立出售或任意拼接。')
    group([79,95,129,135],'语言、服务模式、客户来源','程序分离，待中英文效果验收',
        ['beta/catalog_release.py','beta/domain.py','beta/catalog_runtime.py'],
        ['tests/test_service_mode_context.py','tests/test_source_context.py'],
        '切语言不换服务模式、不推断国籍；证件、供应商服务语言及客户表达语言分别确认。其他语言未验收。')
    group([105],'统计定义','非核心接待本批范围',[],[],
        '保存指标需求；需另定义开口分母、广告入口、事件时间，不能把2.0接待回归说成BI验收。')

    # These links identify corresponding concepts, not proof of acceptance.
    links={1:[9,10,11],2:[31,32,39],3:[19,20],4:[25],6:[25],8:[36,37,38],10:[0,1,3],
        12:[13,21],14:[26,27],15:[0,1,3],16:[34,39,40,41,42],17:[25],18:[19,20],
        21:[29,30],22:[33],23:[48],27:[9,10,11],28:[25],30:[0,1,3],32:[49,50,51,52,53,54,55,56],
        35:[25,26,27],37:[31,32],38:[9,10,11],40:[31,32],43:[47,48],45:[16],50:[33],
        53:[63,64,65,66,67,68,69,70,71,72,73,74,75,76,77],56:[4,13,19,20,21],58:[25],
        60:[29,30],62:[14,22],63:[43,44],65:[33],66:[48],70:[0,1,3],72:[33],73:[17,18,45,46],
        74:[16],83:[47,48],85:[9,10,11],86:[0,1,3],87:[19,20,21],89:[36,37,38,39],
        90:[28],93:[8],96:[29,30],97:[22],98:[19,20],101:[31,32],102:[33],106:[31,32],107:[39],
        110:[43,44],111:[29,30],112:[31,32],117:[16,19,20],118:[13,21],120:[87,88,89,90,91],
        121:[25,26,27],124:[51,53,56,58,61,62],125:[49,52,54,57,59],126:[48],127:[43,44],
        128:[25],129:[4],130:[25],132:[47,48],133:[25],136:[28,31,32],138:[25]}
    for n,indices in links.items():decisions[f'F{n:03}']['configuration_links']=indices
    def override(n,status,note):
        decisions[f'F{n:03}'].update(status=status,specific_finding=note)
    override(8,'历史时机已被后续方向替换，仍有配置冲突','F107提出每日20点；6小时不是额外再发一次。旧配置仍有180/360分钟，需明确各自场景后退役，不叠加运行。')
    override(38,'按新宪法不迁移固定问卷等待','90秒为旧人数按钮流程；2.0模型可以先提供参考，不能固定先问人数或等90秒。')
    override(45,'执行缺口已补，待真实效果验证','新增版本化stop_followups_after_contact_added政策；customer_reports_added停止所有主动任务，provided不等同已加上。排程、到期、在途提交与顾问跟进均检查；客户新问题仍可承接。模型如何理解已加上仍待Flash验证。')
    decisions['F045']['implementation'].extend(['beta/followup_schedule.py','beta/config.py'])
    decisions['F045']['mechanism_tests'].append('tests/test_contact_added_policy.py')
    override(56,'与最新拒联边界冲突','明确拒绝换平台不能不断更换理由索取；犹豫由模型理解。缺文件故障证据不得声称平台传不了。采用最新项目宪法，保留旧要求。')
    override(60,'人数门槛来源冲突','群反馈明确西藏7人以上先介绍再交接，冻结公共配置8人。尚未确认全部产品条件，不发布一个全局人数常量。')
    override(74,'状态区分具备，仍需验收','provided不自动handoff，人工未接管时可继续答疑；不能把F045已加私讯的主动追单限制扩为不回答。')
    override(86,'不迁移隐瞒身份要求','保留团队亲切表达；不能按业务旧建议伪称人工或否认自动化。')
    override(89,'历史频率设想，不叠加生效','后续F107明确每日20点。两天一次不作为第二个并行计时器；若要低频应明确配置而非暗藏提示。')
    override(97,'程序时机具备，模型选择未验收','after_response可按5分钟配置，在成功答复后计时；并非程序自动认定所有报价都要邀联。必须验证模型是否按业务目标安排。')
    override(102,'补充操作已实现，待真实效果验证','advisor_supplement由鉴权顾问明确选择，保留AI归属、撤销旧生成，让同一主模型结合顾问补充继续或等待；已有人工接管不能借补充解除。标注重放保留操作事件，不伪装客户话；图文进度继续保留。')
    decisions['F102']['mechanism_tests'].append('tests/test_advisor_supplement.py')
    override(107,'程序时间具备，旧配置冲突待闭环','daily读取版本化20:00、每日上限及夜间窗口；由模型决定安排。旧间隔冲突和真实持续效果未通过。')
    override(112,'独立时间配置已实现，待真实效果验证','followup_alternative_delay_minutes默认60，页面可修改并编译冻结；从答复成功提交计时，与5分钟联系邀请独立。模型决定是否安排以及到期内容，不保证每次咨询都建任务，不将参考介绍写成选定线路。')
    decisions['F112']['implementation'].append('frontend/src/FollowupPolicyEditor.tsx')
    override(115,'保留业务期限，修正日期理解','业务最终维持原规则不代表认可整月小于30天。月区间与办理提前期分别读取/计算；原30天范围需在产品资料明确。')
    override(116,'资料与带回复交接具备，待效果验证','company_policy迁移公司口径，handoff支持先回复；逐问法、原平台模式和提交状态仍须完整测试。')
    override(117,'状态可表达，具体知识待核对','unusable与provided分开；工具无微信ID关键词拦截。模型需要可检索的原始ID知识与二维码补充方法，并测试正常ID反例。')
    override(125,'当前有效文案已纠正，检索归属已补','2026-12-05回读候选，旧免费藏装文字在原始来源中保留，未在当前有效对客字段发现。桃花两条线的正确说明原放于旧跟进字段，现拆为included/excluded并保留哈希与原文；相关图片已查看，不是藏服拍摄。该结论不是全部素材或真实Flash效果验收。')
    decisions['F125']['mechanism_tests'].append('tests/test_photography_migration.py')
    override(130,'新旧线路内容待逐项比对','需确认仁龙巴替代涉及哪些产品、逐日记录及图片；不能仅改一处名称而保留来古说明。')
    override(140,'不采纳未证实法律及竞品结论','保留可验证的自身服务说明；随团医生违法、必为购物团或高价针剂等没有可靠依据，不能写成事实或新增追单。急救培训和设备也需供应商来源。')

    cases=source['cases']
    assert len(cases)==142 and set(decisions)=={c['id'] for c in cases}
    entries=[]
    for c in cases:
        d=decisions[c['id']]
        for path in d['implementation']+d['mechanism_tests']:assert (ROOT/path).is_file(),path
        assert all(0<=n<92 for n in d['configuration_links'])
        entries.append({'id':c['id'],'date':c['date'],'title':c['title'],'desired':c['desired'],
            'previous_analysis':c['analysis'],'source_case_sha256':hashlib.sha256(json.dumps(c,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
            'message_indices':[e['index'] for e in c['evidence']],
            'evidence_limit':c['evidence_limit'],**d})
    return {'source':str(SOURCE.relative_to(ROOT)).replace('\\','/'),'source_sha256':SHA,'cases':142,
        'scope':'对既有142项反馈整理逐条交叉映射，复读关键冲突原文；不是重新还原不可读截图，也不是142条真实模型测试。',
        'model_calls':0,'new_semantic_acceptances':0,
        'method':'逐条检查摘要、目标和分析，人工分配实现层及配置关联；重点复读15项协作/计时/争议原文。映射不进入运行时。',
        'source_limits':source['source']['images'],'status_counts':dict(Counter(e['status'] for e in entries)),
        'entries':entries}


if __name__=='__main__':
    report=build();DEST.mkdir(exist_ok=True,parents=True)
    (DEST/'historical-feedback-coverage.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    rows=[]
    for r in report['entries']:
        values=[r['id']+' · '+r['date'],r['title']+'\n'+r['desired'],r['layer']+'\n'+r['status'],
            r.get('specific_finding',r['previous_analysis']),', '.join(map(str,r['configuration_links'])) or '配置集合未独立表达',
            '\n'.join(r['implementation']+r['mechanism_tests']),r['remaining_acceptance']]
        rows.append('<tr>'+''.join('<td>'+html.escape(v).replace('\n','<br>')+'</td>' for v in values)+'</tr>')
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>142项历史业务反馈覆盖</title>
<style>body{font:15px/1.8 system-ui;margin:26px;color:#223047}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ced8e5;padding:10px;vertical-align:top;overflow-wrap:anywhere}th{background:#eef4fa}aside{background:#fff5df;padding:16px}a{color:#195ca0}@media(max-width:700px){body{margin:14px}table{display:block;overflow:auto}}</style>
<h1>142项历史业务反馈覆盖 · 2026-12-05</h1><p>对既有反馈摘要逐条映射，并复读关键冲突原文。此表用于安排开发和验收，不能当作运行时规则或已通过测试清单。配置序号对应<a href="business-coverage.html">92项配置表</a>；没有关联序号不代表遗漏，部分需求只存在于聊天反馈。</p>
<aside>已加私讯停止普通追单、顾问仅补充且保留AI归属、参考介绍独立等待配置已补程序实现。三者的模型选择及实际回复效果仍待Flash验收。7/8人、180/360分钟与20点的旧配置冲突继续保留。免费程序测试不能替代Flash真实多轮验收。</aside>
<p>142项均完成归属和待验收映射，本批新增真实模型通过数为0。226张群图未解密、3张转发图缺失，不能复原客户原话、AI原答或成功范例。事实资料、程序能力与回复效果分别验收。</p>
<table><tr><th>来源</th><th>需求</th><th>归属与状态</th><th>处理判断</th><th>配置关联</th><th>实现及机制测试入口</th><th>待验收</th></tr>'''+''.join(rows)+'</table></html>'
    (DEST/'historical-feedback-coverage.html').write_text(page,encoding='utf-8')
    print(json.dumps({'cases':report['cases'],'model_calls':0,'new_semantic_acceptances':0},ensure_ascii=False))
