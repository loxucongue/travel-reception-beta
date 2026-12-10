"""Render bounded, developer-reviewed evidence without changing old verdicts."""
from html import escape
import json
from pathlib import Path
from statistics import median
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/business-trial-20261210'
def read(name):return json.loads((OUT/name).read_text('utf8'))
def text(value):return escape(str(value))

def main():
    cases=[read(f'{cid}-B-1.json') for cid in (1270,1341)]
    probe=read('silence-probe.json');receipt=read('settlement.json')
    suite=ET.parse(OUT/'regression.xml').getroot().find('testsuite')
    checks={k:suite.attrib[k] for k in ('tests','failures','errors','skipped','time')}
    review={
      'reviewer':'Developer evidence review; not business approval or model self-scoring',
      'standard':'2026-12-10 business impact; no perfect-wording gate',
      'cases':[
       {'case':1270,'grade':'needs_improvement','useful':['按客户问题回答日期、车程与单人住宿，未编造缺失团费。','客户表示不去后没有继续邀联。'],
        'material':['第4轮用澳洲航线资料承接未确认出发地的客户，连续举澳洲城市使沟通范围偏移。','多轮询价、讨论后停留在“可以请顾问核价”，没有自然提供自愿联系方式承接；不是因为最终没拿到联系方式而判失败。'],
        'minor':['部分回答较长、反复说明资料来源缺口。','第1轮适应高度、第2轮坐车负担等建议应避免说得过于肯定。'],
        'not_verified':['本轮未测试拒绝出游后自动沉默评估的真实模型等待结果，不能把前半轮不追问当作后续不触达已验证。']},
       {'case':1341,'grade':'needs_improvement','useful':['发现四天参考组合，明确五天产品价不能直接当作四天报价。','保存客户日期但保持年份未确认，没有把推测年份写死。'],
        'material':['客户已说明只询价和看行程，最后仍集中追问延长天数和年份，缺少顺势整理方案及承接的下一步。'],
        'minor':['“小朋友几岁”是未经确认的问法，未写入年龄或儿童人数，本身按润色项处理。','三人成人价示意虽附条件，仍应更清楚地与尚未确认的家庭构成区分；不据此断言已知错误儿童报价。'],
        'not_verified':['没有业务逐例批准，也不是独立保留集。']},
       {'case':'1341-silence-branch','grade':'needs_improvement','useful':['由新政策自动建立评估任务，真实Flash检索新交通与季节资料，展示参考方案，没有重复索取联系方式。'],
        'material':['把分段交通参考推成“天数上其实不赶”，未包含市内接驳、游览、预约和航班限制。','又问尚未安排的航班，未充分承接前文。'],
        'minor':['内容偏长，可缩为一个相关亮点加轻问题。'],
        'not_verified':['仅为上一轮终点的隔离分支，新增政策后的完整生命周期、英语、日界线及真实渠道均未作本批模型验收。']}
      ],'regression':checks,'receipt':receipt,
      'deployment':'Local candidate only; no push, deployment, default release switch, or real send.'}
    (OUT/'developer-review.json').write_text(json.dumps(review,ensure_ascii=False,indent=2),'utf8')
    sections=[]
    for result,data in zip(review['cases'],[*cases,{'dialogue':[probe['result']]}]):
        rows=''.join(f'<h4>{title}</h4><ul>'+''.join(f'<li>{text(v)}</li>' for v in result[key])+'</ul>' for key,title in [('useful','已体现的能力'),('material','影响接待的问题'),('minor','润色与限定说明'),('not_verified','本批未验证')])
        turns=''.join(f'<details><summary>第{i+1}步 · {text(t.get("input") or "沉默评估（没有新增客户消息）")}</summary><pre>{text(t["output"])}</pre><p>执行状态：{text(t["job_status"])}；模型轮数：{text(t.get("metrics",{}).get("rounds"))}。工具和状态原件保存在受保护证据目录。</p></details>' for i,t in enumerate(data['dialogue']))
        sections.append(f'<section><h2>#{text(result["case"])} · 明显影响接待，保留候选</h2>{rows}{turns}</section>')
    timings=[t['metrics']['total_seconds'] for d in cases for t in d['dialogue']]
    html='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>2.0业务效果与沉默评估 · 2026-12-10</title><style>body{margin:0;background:#f3f5f8;color:#203247;font:16px/1.8 system-ui}main{max-width:1060px;margin:32px auto;padding:24px}section,.box{padding:24px;background:white;border:1px solid #dce3eb;border-radius:12px;margin:20px 0}h1,h2,h3{line-height:1.4}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit;background:#f7f9fb;padding:18px}summary{cursor:pointer;padding:12px;border-bottom:1px solid #ddd}table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:10px;border-bottom:1px solid #ddd}a{color:#155ba5}</style><main>
<h1>2.0业务效果与沉默评估</h1><p>2026-12-10｜独立Beta本地候选｜保持一个主接待Agent</p>
<div class="box"><strong>结论：评价标准和沉默调度已实现；本批回复仍有实质缺口，不切换默认版本。</strong><p>不因轻微措辞差异反复重测，也不把程序测试通过当作咨询效果通过。两条真实客户输入链共11轮，另测1次沉默分支。当前资料配历史时间，客户后续话语取自旧会话，不能冒充自然客户反馈或转化率。</p></div>
<h2>为什么这样改、改了什么</h2><table><tr><th>目标</th><th>实现</th><th>意义与边界</th></tr>
<tr><td>表达适应</td><td>候选模式采用地区默认偏好，以客户实际语言和表达修正。</td><td>不从语言推断国籍；本批只实测两条繁体中文会话，不宣称全球验收。</td></tr>
<tr><td>完整咨询与自愿邀联</td><td>修订咨询、联系技能，帮助当前决策，已邀联或拒绝时继续原平台服务。</td><td>方法候选已进入实测，实际邀联推进仍有缺口，不上线强制关键词规则。</td></tr>
<tr><td>沉默后有价值触达</td><td>新增可选开关；完成客户回复后，现有任务队列安排一次value_followup评估。到期仍由同一模型查询、展示、提问或等待。</td><td>程序保证有评估机会，不决定必须发；新消息、人工接管和明确拒联继续校验。旧版本默认关闭。</td></tr>
<tr><td>合理评价</td><td>评审区分可用、可润色、影响接待、关键错误；自动评审与人工复核页面同步说明。</td><td>原失败记录保留，新标准另作复核；不追认旧候选通过。</td></tr></table>
<h2>沉默评估如何工作</h2><p>客户消息 → 主模型答复提交 → 可选政策安排一次评估 → 到期检查会话是否仍有效 → 模型读取当前对话，选择有价值内容或等待。模型已安排跟进时保留原任务；不叠加第二条。主动触达和顾问补充不会自动无限续排。</p>
<p>业务在“跟进时间与边界”开启“答复客户后自动安排一次沉默评估”，延迟沿用现有可编辑时间。它仍受每天一次、业务时区、夜间暂停、有效期约束；尚未实现按每位客户当地时区自动安排。</p>
<h2>验证范围</h2>'''
    html+=f'<p>最终程序回归：{text(checks)}。前端TypeScript与Vite构建通过；Playwright在真实组件隔离页验证开关状态和390px布局。没有把组件检查称为登录、发布保存或整站验收。初轮评审测试替身依赖旧提示开头造成19项失败，已恢复稳定前缀并保留初轮记录。</p><p>11轮客户回复总耗时中位数约{median(timings):.1f}秒；不是生产SLA。费用{receipt["cost_and_reservations_cny"]:.6f}元，余额{receipt["remaining_authorized_cny"]:.6f}元，无未结算预留。</p>'
    html+=''.join(sections)
    html+='''<section><h2>下一步按影响处理</h2><ol><li>修正市场资料在未确认出发地时的适用表达，以及参考交通条件在方案适配中的使用；不增加地区关键词分支。</li><li>用已发现的销售机会做定向分支，检查是否提供具体承接选择；无需要求每轮邀联或统一句式。</li><li>人工测试看是否能解决问题、尊重客户、形成下一步；可接受但可润色直接记录意见，不反复推翻整段。</li><li>扩大英语及其他模式、拒联后的真实模型沉默分支与完整生命周期前先核预算。40独立场景、风险重复、30分钟并发观察及部署验收仍未完成。</li></ol><p>本次没有推送、部署或切换默认版本；没有向真实客户发消息。功能代码与方法候选分开保存，现有审核版本保留。</p><p>受保护证据：private/business-trial-20261210（逐轮结果、实际调用、候选资料哈希、费用结算、回归XML、开发复核）。运行记录不包含模型内部思考。</p></section></main></html>'''
    (ROOT/'docs/business-outcome-20261210.html').write_text(html,'utf8')
    print(json.dumps({'report':'docs/business-outcome-20261210.html','regression':checks,'cost':receipt['cost_and_reservations_cny']},ensure_ascii=False))

if __name__=='__main__':main()
