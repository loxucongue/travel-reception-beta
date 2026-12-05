"""Source-locked manual audit decisions; documentation only, never runtime policy."""
import hashlib
import html
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
SOURCE=ROOT/'private/catalog-v2/production-20261202/business-requirements.json'
DEST=ROOT/'docs/flash-hardening-20261205'


def build():
    raw=SOURCE.read_bytes()
    assert hashlib.sha256(raw).hexdigest()=='b3ad3ee34793cbb4f67af3eeaab554727b88050ee559f48d022966fa191885f0', 'Source changed: repeat manual review'
    records=json.loads(raw)
    assert len(records)==92, 'New source requires a fresh manual review'
    entries={}
    def group(indices,status,layer,decision,code,tests,acceptance):
        for index in indices:
            assert index not in entries
            row=records[index]
            entries[index]={'index':index,'source_section':row['source_section'],'source_key':row['source_key'],
                'original_sha256':hashlib.sha256(json.dumps(row['original'],ensure_ascii=False,sort_keys=True).encode()).hexdigest(),
                'status':status,'layer':layer,'decision':decision,'implementation_references':code,
                'related_tests':tests,'remaining_acceptance':acceptance}
    config=['beta/catalog_release.py']
    comm=['tests/test_communication.py','tests/test_communication_contract.py']
    follow=['tests/test_followup.py','tests/test_followup_horizon.py']
    group([0,1,3,5,6],'资料与方法已迁移待效果','模式与技能','冻结来源中的China2Go品牌及自然专业表达已迁为版本化方法；不照搬开场模板、不声称台湾真人身份。',['scripts/lifecycle_knowledge.py','docs/flash-hardening-20261205/contact-method-review.json'],['tests/test_contact_method_migration.py'],'真实Flash验证长对话不重复开场、身份准确及按客户语言自然表达。')
    group([2,7],'旧实现待替换','展示与执行','发送间隔和固定字数上限属于旧实现；Beta不接真实渠道，不用固定字数裁剪回答。', ['beta/catalog_execution.py'],['tests/test_introduction.py'],'未来接渠道时单独定义限速；本批验收实际内容完整性和长度适当性。')
    group([4,13,19,20,21],'部分覆盖','模式与联系方法','先回答、再自然邀联；不要求先齐线路、人数、日期。sales模式与原平台模式分开。',config+['beta/communication.py'],comm,'真实Flash验证资料未齐仍能给价值并合理邀联，不能把工具可用当效果通过。')
    group([8],'程序覆盖待效果验证','模型交接与执行','客户主动要求人工由模型理解；handoff记录交接并停止后续执行。',['beta/catalog_execution.py','beta/execution_guard.py'],['tests/test_catalog_terminal.py'],'多种表达及已接管情况下不抢答。')
    group([9,10,11,12,15],'按新宪法替换','需求发现技能','固定人数问卷、等待90秒和咨询轮次门槛不迁移；按客户已有信息和本轮任务自主决定补问。',config,['tests/test_catalog_runtime.py'],'广告人数不入需求、补问不重复、没有想法时先启发；需真实多轮验证。')
    group([14],'部分覆盖','联系技能与调度','次日邀联可使用每日评估能力，是否安排由模型决定；不是每位客户自动次日邀联。',['beta/followup_schedule.py','beta/followups.py'],follow+['tests/test_followup_schedule.py'],'真实Flash次日需求/拒联/已邀联长对话待测。')
    group([22],'程序覆盖待效果验证','联系方法与调度','after_response使用已发布延迟（默认5分钟），本轮答复提交成功后才启用；语义是否应邀联仍交模型。',['beta/catalog_actions.py','beta/followup_schedule.py','beta/catalog_runtime.py'],follow+['tests/test_followup_schedule.py'],'模型能否在报价后合理安排仍待Flash验证；程序测试证明时机和取消，不证明邀联效果。')
    group([16],'部分覆盖','联系方式状态与交接','已留资不重复索取；新增版本化已加私讯停止主动跟进政策，单纯provided不等于已加上。',['beta/communication.py','beta/catalog_execution.py','beta/config.py'],comm+['tests/test_contact_added_policy.py'],'留资后正常答疑、人工介入后停止；模型正确区分provided与customer_reports_added仍待真实长对话验证。')
    group([17,18,45,46],'资料与方法已迁移待效果','联系方法与渠道资料','渠道列表、Email客户主动及特定渠道不便时的备选方式已迁移；补入wxid原始ID请求二维码的有来源资料，不把拒绝所有换平台当作改问Email机会。',['scripts/lifecycle_knowledge.py','docs/flash-hardening-20261205/contact-method-review.json','beta/communication.py'],comm+['tests/test_contact_method_migration.py'],'模拟执行确认读取与状态提交；真实Flash需验证原始ID、他人ID、拒联、已提供地址及中英文，不按固定词句评分。')
    group([23,24,35],'Beta范围排除','渠道执行','不接正式收件箱、不迁移真实发送开关；原配置只保留来源。',[],[],'将来接入真实渠道需单独授权和发送验收。')
    group([25],'资料已导入待效果','产品目录与介绍','九条线路已迁移；导入不等于每条业务效果通过。',['scripts/lifecycle_catalog.py','beta/catalog.py'],['tests/test_introduction_migration.py'],'逐条完整介绍、报价与局部答疑，保留停用/当前使用证据。')
    group([26,27],'程序覆盖待效果验证','需求与介绍状态','允许换线；客户事实与选线、推荐分别保存，旧介绍不得重放。',['beta/catalog_execution.py'],['tests/test_introduction.py','tests/test_catalog_runtime.py'],'多轮改口保留人数日期，已展示记录正确失效和续接。')
    group([28],'需政策复核','承接范围与方法','目录外不统一等于转人工；应区分确实不能承接与缺少可推荐资料。',config,[],'审核旧consult_advisor与自主发现能力的适用边界，之后加反例。')
    group([29,30],'来源冲突','产品适用条件与交接','页面8人、既有线路流程7人冲突；不选择一个数写进全局代码。',['beta/catalog.py'],[],'按产品确认阈值及先介绍后交接顺序；未审核不宣称统一。')
    group([31,32],'部分覆盖','跟进技能与素材选择','模型结合兴趣和已展示内容选择资料；旧固定素材规则与固定次数不能直接搬成分支。',config+['beta/catalog_execution.py'],follow,'无需求客户不强问卷；已用素材不重复；主动联系是否有价值由模型判断。')
    group([33],'程序覆盖待效果验证','人工交回与定时任务','已增加鉴权顾问事件、可配置30分钟等待和单次跟进权限；人工归属不清除。顾问继续回复重计时，客户回复取消，手动恢复才开启完整AI。',['beta/human_control.py','beta/followups.py','beta/execution_guard.py','frontend/src/AdvisorControls.tsx'],follow+['tests/test_human_control.py'],'API/模拟模型/标注重放与浏览器已验证；真实Flash不重答、不改顾问报价的质量仍待验证；无真实渠道。')
    group([34,40,41,42],'程序覆盖待效果验证','执行政策','保留跟进开关、夜间不触达和每天最多一次；七天期限另有程序来源。',['beta/config.py','beta/followups.py'],follow,'冻结版本下跨日、跨时区、重启、拒联及人工接管共同验证。')
    group([36,37,38],'未闭环','调度政策','旧360/180分钟间隔仍需与20点业务要求逐项取舍，不把两套计时重复执行。',['beta/catalog_execution.py','beta/config.py'],follow,'固定间隔是否保留需结合场景审核；不静默迁成额外强制发送。')
    group([39],'程序覆盖待效果验证','调度政策','daily使用发布版本中的本地时间（默认20点），已跟进当日改取次日。页面可编辑。',['beta/followup_schedule.py','frontend/src/FollowupPolicyEditor.tsx'],follow+['tests/test_followup_schedule.py'],'真实Flash选择及长期运行待验证；任务到期不等于强制发送。')
    group([43,44],'部分覆盖','邀联技能','家庭讨论和非当期日期可自然邀请一次；不使用关键词触发，不承诺保留房间。',config,comm,'考虑/致谢/拒联/已邀联长对话对照；当前技能框架不代表稳定效果。')
    group([47,48],'素材已导入待逐项核对','产品事实与素材','车辆、绒布浴室图片必须按对应产品/季节/房型取证，不能全西藏共用。',['beta/catalog.py','beta/catalog_service.py'],['tests/test_introduction_migration.py'],'逐张核对资产与原件；客户只问图片时不发送整套追单。')
    group([49,52,54,57,59],'候选权益纠正与检索验证','权益事实','原始旧素材文案含免费藏装拍摄；2026-12-05核对当前候选有效对客字段未发现该旧承诺。桃花两线正确权益已拆入标准包含/不含字段，旧跟进字段停用；关联休憩照片已查看，不作为藏服拍摄依据。',['scripts/lifecycle_catalog.py','scripts/lifecycle_price_rules.py'],['tests/test_photography_migration.py'],'测试资料取舍不代表供应商批准；其他相关素材及最终Flash回答仍需验收。')
    group([50,55,60,64,65,78,82],'素材已导入待逐项核对','景观事实与素材','星空、日照金山、冰川等不能保证天气或现场安全；今日份不可当照片拍摄日期。',['beta/catalog.py'],['tests/test_introduction_migration.py'],'真实素材地点/季节/来源与天气边界逐项审核，多轮问能否保证。')
    group([51,53,56,58,61,62],'资料已统一待合同核对与效果','合同与承诺事实','九条线路的购物资料按产品合并来源，介绍与答疑共同引用；桃花未注明金额时不套其他线路5000元。供氧性能和票额预留未核实的表述已作测试取舍，原文留存。',['scripts/lifecycle_claim_review.py','docs/flash-hardening-20261205/claim-review.json'],['tests/test_claim_review_migration.py'],'仍需核对正式合同金额、条件、版本；真实Flash验证比较不贬损同行、不把条件资料说成已预订或保证，程序通过不等于模型效果通过。')
    group([63,66,67,68,69,70,71,72,73,74,75,76,77,79,80,81,83,84,85,86],
          '素材已导入待逐项核对','资料、素材与跟进方法','保留产品范围和图片；跟进主题由模型择取，不迁移整段固定追单。礼品、费用、定制与替代线路各自取证。',
          ['beta/catalog.py','beta/catalog_execution.py'],['tests/test_introduction_migration.py','tests/test_followup.py'],
          '逐条核对原文与有效事实/素材关联；用品、替代线路和定制承诺不能靠共用文案推断。')
    group([87,88,89,90,91],'冲突与资料待核对','北京产品与跟进方法','北京旧逐日素材顺序尚未完成模型选择方式的效果验收；订票不保证库存，去除无依据同行贬损；摄影权益及滑道年龄需来源。',
          ['beta/catalog.py','beta/catalog_execution.py'],['tests/test_introduction_migration.py'],
          '先明确逐日顺序是否硬业务要求；五条各自核对承诺、限制及季节后再测试。')
    assert set(entries)==set(range(92))
    for entry in entries.values():
        for path in entry['implementation_references']+entry['related_tests']:
            assert (ROOT/path).is_file(), path
    return {'source':str(SOURCE.relative_to(ROOT)).replace('\\','/'),'source_sha256':hashlib.sha256(raw).hexdigest(),
        'scope':'2026-12-02冻结配置的92项人工分类。不是今天线上重采样，也不代表全部业务反馈。',
        'test_semantics':'related_tests只定位相关机制；未逐条运行原场景前不能解释为该业务效果已通过。',
        'historical_feedback':{'path':'docs/business-feedback-20261129/feedback-register.json','cases':142,
                               'status':'142项归属及配置关联已完成，逐例效果未验收；截图缺口保留。',
                               'coverage_report':'docs/flash-hardening-20261205/historical-feedback-coverage.json'},
        'additional_requirement':{'name':'最后客户消息起七天停止主动跟进','source':'1.0 reception_v3/followup_window.py及既有业务约定',
          'status':'已补程序边界；未进行新的Flash效果调用','tests':['tests/test_followup_horizon.py'],
          'note':'调度许可期限，不代表渠道保证可发送；原平台答疑不受该主动跟进期限阻断。'},
        'entries':[entries[i] for i in range(92)]}


if __name__=='__main__':
    report=build();DEST.mkdir(parents=True,exist_ok=True)
    (DEST/'business-coverage.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
    rows=[]
    for r in report['entries']:
        cells=[str(r['index']),r['source_section']+'.'+str(r['source_key']),r['status'],r['layer'],r['decision'],
               '\n'.join(r['implementation_references']+r['related_tests']),r['remaining_acceptance']]
        rows.append('<tr>'+''.join('<td>'+html.escape(c).replace('\n','<br>')+'</td>' for c in cells)+'</tr>')
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>1.0业务要求覆盖审计</title>
    <style>body{font:15px/1.7 system-ui;margin:28px;color:#223047}table{border-collapse:collapse;width:100%}td,th{border:1px solid #ccd5df;padding:9px;vertical-align:top;overflow-wrap:anywhere}th{background:#eef4fa}</style>
    <h1>1.0业务要求覆盖审计 · 2026-12-05</h1><p>92项冻结配置逐项分类。实现引用和相关测试是核对入口，不能替代真实Flash效果验收。<a href="historical-feedback-coverage.html">历史142项反馈</a>已逐项映射归属和相关配置，效果仍未逐例验收。</p>
    <p>答复后延迟、每日时间和顾问回复后单次跟进已有配置和执行测试，模型效果仍待验收。主要缺口：旧间隔冲突，7/8人交接冲突，旧素材中的条款、逐条资料核对及真实模型效果。品牌与渠道方法已补来源迁移，效果仍待验证。七天停止主动跟进已补程序保护，不阻止客户主动提问。</p>
    <p>旧配置不直接成为运行规则。本报告不修改正式接待，也不批准任何未确认业务承诺。</p>
    <table><tr><th>序号</th><th>来源</th><th>状态</th><th>归属</th><th>处理判断</th><th>代码及相关测试</th><th>待验收</th></tr>'''+''.join(rows)+'</table></html>'
    (DEST/'business-coverage.html').write_text(page,encoding='utf-8')
    print(json.dumps({'entries':len(report['entries']),'source_sha256':report['source_sha256']},ensure_ascii=False))
