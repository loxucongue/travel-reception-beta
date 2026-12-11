"""Publish reviewed dialogue evidence; never derive a quality grade from wording."""
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
BATCHES=('lifecycle-20261211/calibration','advisor-quality-20261211','advisor-history-20261211',
    'advisor-receipts-20261211','advisor-calendar-20261211','advisor-timing-20261211',
    'advisor-contact-method-20261211')


def read(p):return json.loads(p.read_text('utf8'))


def public_dialogue(path):
    p=read(path)
    return {'case':p['case']['source_conversation_id'],'complete_customer_tape':p.get('customer_tape_complete',False),
        'release_digest':p['digest'],'scope':'真实客户原话连续回放；新模型回答后续并非客户实测反应，不用于宣称转化提升。',
        'turns':[{'customer':t.get('input'),'background':t.get('background_task'),
            'reply':t.get('output',''),'status':t.get('job_status'),'action':t.get('terminal_action'),
            'tool_results':[{'name':e['name'],'status':e['result'].get('status')} for e in t.get('tool_evidence',[])],
            'invitation_receipts':len(t.get('invitation_history',{}).get('recorded_contact_invitations',[])),
            'first_effective_seconds':t.get('metrics',{}).get('first_effective_seconds'),
            'total_seconds':t.get('metrics',{}).get('total_seconds')} for t in p['dialogue']]}


def main():
    target=ROOT/'private/advisor-contact-method-20261211'
    reviews=read(target/'manual-review.json')
    baseline=[]
    notes={
        1658:('可用但可润色','能回应独旅、文化和放松需求；单人报价缺失时没有套双人价；扩展天数与邀联有具体用途。末轮文字邀请没有结构化执行记录，执行完整性仍有缺口。'),
        1594:('明显影响接待，需修正后复测','能解释拼团条件并询问步行能力，未保证供氧能避免高反；但“2～3位安排成同房也比较单纯”和“桃花村、鲁朗林海一带相对好走”缺少相应房型或无障碍依据。资料中可调整游览方式也应明确适用团型。判定不以长短或未留资为依据。'),
        1908:('可用','识别误点；收到明确拒收后记录declined，后续致谢没有重启推销。两条旧主动跟进任务已取消。')}
    for case,(grade,reason) in notes.items():
        d=public_dialogue(ROOT/f'private/advisor-timing-20261211/breadth/{case}-B-1.json')
        d.update(grade=grade,review=reason);baseline.append(d)
    candidates=[]
    for item in reviews['cases']:
        d=public_dialogue(target/item['file'])
        import hashlib
        if hashlib.sha256((target/item['file']).read_bytes()).hexdigest()!=item['sha256']:
            raise ValueError('Reviewed result changed: '+item['file'])
        d.update(grade=item['grade'],review=item['review'],repeat=item['repeat']);candidates.append(d)
    settlements=[read(ROOT/f'private/{b}/settlement.json') for b in BATCHES]
    total=sum(s['known_cost_cny'] for s in settlements)
    if any(s['unresolved_request_count'] for s in settlements):raise ValueError('Unsettled request')
    data={'quality_gate':'not_passed','deployed':False,'reviewer':'开发逐例复核，不是模型评分或业务批准',
        'baseline':baseline,'contact_method_candidate':candidates,
        'changes':['update_trip与方案引用共用topic参数契约；模型参数错误在执行前返回invalid_arguments，不再误记技术故障。',
            '候选邀联技能增加一段现有present工具的执行方法；邀联时机仍由模型选择，没有关键词拦截，也不强制每轮邀联。'],
        'diagnostic':{'explicit_missing_timing_fields':'未采纳。三次小范围诊断中仍有无依据假期范围及其他推断；不能证明仅靠再列缺项能改善。',
            'scope':'诊断不是完整工具循环或严格单变量架构对照。'},
        'tests':{'current_full_suite':1110,'warnings':2,'seconds':368.74,'topic_contract_related':71},
        'cost':{'breadth_and_diagnostic_cny':settlements[-2]['known_cost_cny'],
            'contact_method_cny':settlements[-1]['known_cost_cny'],
            'dec11_first_50_spent_cny':total,'first_50_remaining_cny':50-total,'unresolved_requests':0,'expanded_150_allocated_cny':0},
        'open_items':['#1495日期含义误述仍未解决，不因其他会话可用而注销。',
            '六条新资料明确继承的1.0基础产品恢复仍待明确范围决定；离线拆分草稿未启用，缺失价格不能靠话术弥补。',
            '行动不便建议的产品适用条件和事实范围需要整理；不直接把另一服务形态的可调整方式变为当前产品承诺。',
            '销售模式需明确业务主推范围；在没有广告绑定产品时，不能把任选相似线路当作已命中客户目标。通过模式配置提供推荐起点，不用语言或关键词硬判客户国籍及线路。',
            '尚未完成全体在售产品与中英文覆盖、独立保留集复核、当前候选浏览器验收和30分钟并发观察。',
            '当前小样本不能作为90%全场景通过率；没有真实客户试用或转化提升证据。']}
    out=ROOT/'docs/advisor-breadth-20261211'
    out.with_suffix('.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    def section(case):
        turns=''.join('<details><summary>'+html.escape(t['customer'] or '定时触达评估')+'</summary><pre>'+html.escape(t['reply'] or '[未发送，选择等待]')+'</pre><p>执行状态：'+html.escape(str(t['status']))+'；累计邀联记录：'+str(t['invitation_receipts'])+'</p></details>' for t in case['turns'])
        return '<section><h3>#'+str(case['case'])+' '+html.escape(case['grade'])+'</h3><p>'+html.escape(case['review'])+'</p>'+turns+'</section>'
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>顾问方法扩展验证</title>
<style>body{font:16px/1.7 system-ui;max-width:1050px;margin:40px auto;padding:0 24px;background:#f5f7fa;color:#243145}section{background:white;padding:24px;margin:18px 0;border-radius:12px}pre{white-space:pre-wrap;font:inherit}summary{cursor:pointer;padding:12px}h2{margin-top:40px}</style>
<h1>顾问方法扩展验证与邀联执行衔接</h1><p>2026-12-11 · 完整阶段未验收 · 未部署</p>
<section><h2>为什么调整验证方向</h2><p>前几轮围绕一个日期失败案例，无法反映完整咨询能力。本轮保留已知失败，扩展到独旅规划、长辈行动顾虑、误点与明确拒收，分别检查回复效果、依据和执行状态。不因措辞、符号、略长或没拿到联系方式单独判失败。</p><p>这批使用真实客户原话，接入新的模型回答与后台任务；它是连续演练，不代表原客户会对新回答作出同样反应。</p></section><h2>扩展前的三条真实会话回放</h2>'''
    page+=''.join(section(c) for c in baseline)
    page+='<h2>修正与候选验证</h2><section><p>'+html.escape(' '.join(data['changes']))+'</p><p>参数分类修正后71项相关测试通过；最终完整程序回归1110项通过、2项既有依赖弃用警告，耗时368.74秒。这些计数不是业务正确率。</p></section>'
    page+=''.join(section(c) for c in candidates)
    page+='<section><h2>仍未完成</h2><ul>'+''.join('<li>'+html.escape(i)+'</li>' for i in data['open_items'])+'</ul></section>'
    page+=f'<section><h2>费用与交付边界</h2><p>扩展及诊断¥{settlements[-2]["known_cost_cny"]:.4f}，邀联方法候选¥{settlements[-1]["known_cost_cny"]:.4f}；12月11日首批累计¥{total:.4f}，余¥{50-total:.4f}。未知用量0，未使用预留已归还，其余150元未扩大。</p><p>程序修正、候选方法、资料缺口与业务质量分别记录；没有切换默认Beta，没有触达真实客户。</p><p><a href="advisor-calendar-20261211.html">日期工具与已知失败</a> · <a href="advisor-quality-plan-20261211.html">阶段总计划</a></p></section></html>'
    out.with_suffix('.html').write_text(page,'utf8')
    coverage_path=ROOT/'docs/advisor-business-coverage-20261211.json'
    coverage=read(coverage_path)
    updates={0:'有真实中文样例；仍需完整市场与语言范围验收。',
        1:'江南独旅与天数承接有可用样例；日期理解失败仍保留。',
        4:'江南单人未套用双人价；六条继承产品价格缺口未解除。',
        6:'邀联方法重复回放及拒收反例见最新报告；仅为已跑样本的证据。',
        7:'实际后台演练既有补充亮点，也有选择wait；拒收后的任务已取消。',
        9:'参数分类修正后71项相关回归、最终完整回归1110项通过；未部署，未验证真实渠道发送。'}
    for index,review in updates.items():
        coverage['requirements'][index]['latest_review']=review
    coverage['latest_evidence']='advisor-breadth-20261211.html'
    coverage['review_limit']='Developer case review, not business acceptance. Positive sampled outcomes do not establish whole-catalogue or multilingual acceptance.'
    coverage_path.write_text(json.dumps(coverage,ensure_ascii=False,indent=2),'utf8')
    plan_path=ROOT/'docs/advisor-quality-plan-20261211.html'
    plan=plan_path.read_text('utf8').replace(
        '2026-12-11 · 状态：设计与代码定位完成；本计划尚未实施、未新增模型调用、未发布。',
        '2026-12-11 · 状态：计划执行中。已完成部分上下文、执行记录与工具参数改造；已进行真实回放，整体验收未通过、未发布。各批事实与费用见文末更新。')
    marker='<!-- breadth-evidence-20261211 -->'
    if marker not in plan:
        plan=plan.replace('</body></html>',marker+'<section><h2>扩展案例与方法执行衔接</h2><p>新增江南独旅、长辈顾虑、误点拒收三条连续演练；补充邀联技能的执行方法并独立重复验证。改善和仍存失败分别保留，不能据此推算全量90%通过率。</p><p>完整回复、方法候选、程序修正、费用与未完成项见<a href="advisor-breadth-20261211.html">最新扩展报告</a>。六条继承资料恢复范围仍未生效；日期误述、完整产品/语言覆盖和发布验收继续保留。</p></section></body></html>')
    plan_path.write_text(plan,'utf8')
    print(json.dumps(data['cost']))


if __name__=='__main__':main()
