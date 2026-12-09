"""Build a de-identified engineering report from the frozen causal batch."""
import html
import json
from pathlib import Path
from statistics import median
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'private/causal-20261209'


def read(path): return json.loads(path.read_text(encoding='utf8'))
def esc(value): return html.escape(str(value))


def main():
    groups = [('旧上下文 A / 新上下文 B', BASE),
              ('事实限定关联候选', BASE/'qualified-replays'),
              ('替换接待方法候选', BASE/'method-replays')]
    runs = []
    for group, folder in groups:
        for path in sorted(folder.glob('*-[AB]-*.json')):
            data = read(path)
            turns = [t for t in data['dialogue'] if 'input' in t]
            runs.append({'group':group,'file':str(path.relative_to(ROOT)),
                'label':data['label'],'case':data['case']['source_conversation_id'],
                'customer_turns':len(turns),'generated_replies':sum(bool(t['output']) for t in turns),
                'tape_complete':data.get('customer_tape_complete',False),
                'statuses':[t['job_status'] for t in turns],
                'characters':[len(t['output']) for t in turns if t['output']],
                'durations_seconds':[t['metrics']['total_seconds'] for t in turns if t.get('metrics',{}).get('total_seconds')],
                'digest':data['digest']})
    checkpoints = [read(p) for p in sorted((BASE/'checkpoints').glob('*.json')) if not p.name.endswith('-request.json')]
    suite = ElementTree.parse(BASE/'final-regression.xml').getroot().find('testsuite')
    settlement = read(BASE/'settlement.json')
    findings = [
        {'area':'上下文事实保留','status':'已修复并验证','evidence':'同一原始工具记录重建：修改前 rating_authority 缺失，只保留展示；修改后完整产品事实及其限定仍在。','remaining':'此改动不保证模型每次都正确解释事实。'},
        {'area':'局部检索限定关联','status':'已实现；两个江南父事实完成绑定','evidence':'只读取 included 时也返回四钻的评级机构、星级等价未知；比较、介绍、展示同样保留。','remaining':'没有自动判定全库的限定关系；其他关联仍须根据来源审定。'},
        {'area':'素材地点冲突','status':'候选中已撤下精确地点用途','evidence':'同画面在原件中分别标为拙政园与胡雪岩故居；移除四个实体及一个介绍包中的该素材引用。','remaining':'未凭建筑外观猜测正确地点；原文件和来源保留，地点仍未确认。'},
        {'area':'短方法替换','status':'效果未通过','evidence':'江南仍问“小孩几岁”，客户只说一家三口；未确认年份即判断一月中不属特殊节假日；四天窗口仍被推动对齐五天。','remaining':'不发布此技能候选，不将较短回复等同于较好回复。'},
        {'area':'西藏连续咨询','status':'效果未通过','evidence':'没有捏造当前价格，但出现未核实的拉车长短排序、把建议三月下旬写成客户需求；当轮邀请不足，且反复说明资料缺项。','remaining':'资料缺项、状态误记和表达方法分别处理，不能统统要求业务补资料。'},
        {'area':'模型与输入诊断','status':'有限结论','evidence':'方法位置后移未消除错误；同一 Flash 高推理仍有无依据日期推演；人工聚焦输入的不同重复结果并不稳定。','remaining':'尚不能认定 Flash 达到能力上限，也不能认定增加提示词或提高推理即可解决。'},
    ]
    result = {'scope':'Development verification, not production or business acceptance',
        'model':'deepseek-flash','reviewer':'developer qualitative review; no model judge or business signoff',
        'runs':runs,'independent_real_conversations':len({r['case'] for r in runs}),
        'customer_turn_submissions':sum(r['customer_turns'] for r in runs),
        'checkpoint_probes':len(checkpoints),
        'regression':{k:suite.attrib[k] for k in ['tests','failures','errors','skipped']},
        'cost':settlement,'source_inventory':read(BASE/'latest-inventory.json'),
        'findings':findings,'quality_gate':'failed','default_release_changed':False,'deployed':False,
        'limits':['Same historical customer tape can diverge from newly generated replies; no autonomous simulated customer or conversion claim.',
                  'Current approved development catalogue used under historical clocks; not historical-price validation.',
                  'Provider diagnostics omit ephemeral reasoning and credentials; checkpoint probes do not execute returned tools.',
                  '40 independent scenarios, language quotas, held-out acceptance and 30-minute soak not completed in this batch.',
                  'Browser interaction and deployment entry checks not performed; no deployment attempted.']}
    (BASE/'review-summary.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    cards = ''.join(f'<article><b>{esc(f["area"])}</b><p class="status">{esc(f["status"])}</p><p>{esc(f["evidence"])}</p><p class="muted">边界：{esc(f["remaining"])}</p></article>' for f in findings)
    rows = ''.join('<tr>'+''.join(f'<td>{esc(v)}</td>' for v in [r['group'],r['label'],r['customer_turns'],r['generated_replies'],
        '完整客户输入带' if r['tape_complete'] else '未完成',round(median(r['durations_seconds']),1) if r['durations_seconds'] else '—'])+'</tr>' for r in runs)
    document = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>旅游接待2.0 · 根因改造与真实回放 2026-12-09</title><style>
body{{font-family:system-ui,"Microsoft YaHei",sans-serif;background:#f1f5f9;color:#182b3b;line-height:1.75;margin:0}}main{{max-width:1120px;margin:auto;padding:32px 24px}}h1{{font-size:30px;line-height:1.35}}h2{{margin-top:34px;color:#163f61}}.lead{{border-left:5px solid #b96b26;background:#fff7e8;padding:18px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:16px}}article{{background:white;border:1px solid #d7e0e8;border-radius:10px;padding:20px}}.status{{font-weight:600;color:#934516}}.muted,small{{color:#526779}}table{{border-collapse:collapse;width:100%;background:white;font-size:14px}}td,th{{padding:10px;border:1px solid #d7e0e8;text-align:left}}.scroll{{overflow:auto}}code{{overflow-wrap:anywhere}}li{{margin:8px 0}}@media print{{body{{background:white}}main{{padding:0}}article{{break-inside:avoid}}}}</style><main>
<small>开发验证记录 · 数据、配置与模型指纹冻结 · 不含真实客户联系方式</small>
<h1>已修复事实传递缺口，业务效果仍未达到发布门槛</h1>
<p class="lead">本批完成通用事实保留、限定关联、诊断追踪和冲突素材处理。后端 {esc(suite.attrib['tests'])} 项测试通过，前端构建及限定展示静态渲染通过。但真实对话仍出现无依据推断及推进不当。<b>未切换默认版本、未部署、未触达真实客户。</b></p>
<h2>1. 为什么做、改了什么、证据与局限</h2><div class="grid">{cards}</div>
<h2>2. 真实会话测试到底测了多少</h2>
<p>使用 #1216 北京、#1270 西藏、#1341 江南三条真实客户咨询，共 19 条不同客户输入；重复比较共 {result['customer_turn_submissions']} 次客户输入提交、{len(runs)} 次回放。模型接续自己的新回复，运行实际工具与状态保存，并在历史消息间隔内执行可运行的后台任务。<b>重复提交不算新的独立场景。</b></p>
<div class="scroll"><table><tr><th>阶段</th><th>回放</th><th>客户输入</th><th>生成回复</th><th>输入带状态</th><th>单轮中位秒</th></tr>{rows}</table></div>
<p>耗时是该批本地回放的单轮运行值，不含轮间后台工作，也不等于生产并发延迟。#1216 B 最后一条输入因已交接而取消 AI 作答，保留接管保护；不能计作一次正常 AI 回答通过。</p>
<p>另做 {len(checkpoints)} 次固定输入诊断，包括方法位置、人工聚焦事实、移除此前 AI 文本和同一 Flash 高推理档位。诊断中不执行工具；强制回答阶段与自然 Agent 回放分别记录。人工聚焦后的某次回答改善，不能证明自动检索已解决。</p>
<h2>3. 当前仍不合格的具体表现</h2><ul>
<li>客户只说“一家三口”，回复仍直接问“小孩几岁”；这是把推测变成前提。</li>
<li>客户只给日期窗口，模型仍容易补出航班、完整游玩日或节假日适用判断；算术正确不代表旅行安排成立。</li>
<li>西藏客户问日期和拉车，模型在没有行车时长的资料下排列哪段最长、哪天轻松；建议的“三月下旬”又被写成客户需求。</li>
<li>减掉重复邀联不等于推进做好：短方法候选中，核价需求仍未自然转成可选择的联系方式承接，回复也偏长。</li></ul>
<p>这些结论来自开发逐例核对，不是模型自动评分，也不是业务签收。没有计算“90%通过率”：三个开发案例不足以证明整体效果，且已有关键错误。</p>
<h2>4. 程序验证与中间失败</h2><p>最终全量 {esc(suite.attrib['tests'])} 通过，0 失败、0 错误；另有两条 Paramiko 依赖弃用警告。新增事实关联字段最初改变旧资料的序列化哈希，曾导致 19 失败、51 错误；已修复空关联不输出，并重跑全量。中间失败 XML 保留，不伪装成既有基线问题。</p>
<p>关联限定的必要校验保护来源、权限与作用范围：同对象引用合法且无循环；私有、过期或不适用的限定不能被绕过而暴露裸事实。没有新增关键词语义裁决、强制选线词或回复固定句检查。只读事实改造没有更改主 Agent 循环。</p>
<p>前端 tsc/Vite 构建通过；实际 ToolResult 静态渲染检查覆盖嵌套限定。本批没有进行浏览器交互验收或部署验收。</p>
<h2>5. 新取得的真实资料</h2><p>从1.0本地事件库只读取得一致快照：1,963 条会话、64,842 条消息，最新记录为北京时间 2026-12-09 23:01。整理出 1,927 条有文本客户输入的候选、6,338 个客户回合，其中 117 条至少10轮。相对旧快照新增287条候选会话。</p>
<p>已隔离20条新会话作为保留测试候选，未参与本轮方法修改、未付费运行。仍需脱敏、指代和附件依赖审核；有431条纯附件消息，当前只有计数，没有图片内容。不能声称已经取得 Chatwoot 平台全部完整历史，更不能声称已测全量。</p>
<h2>6. 费用与发布状态</h2><p>沿用12月8日授权；本批实际计费 <b>¥{settlement['known_cost_cny']:.4f}</b>，未结算预留 {len(settlement['unresolved'])} 项，原授权当前可用 <b>¥{settlement['remaining_authorized_cny']:.4f}</b>。8元是从原余额隔离的上限，不是新增授权；未使用部分已退回原账本。</p>
<table><tr><th>方面</th><th>状态</th></tr><tr><td>架构／通用工具</td><td>本地改造与确定性回归完成</td></tr><tr><td>资料</td><td>限定关联和冲突素材候选完成，原件保留</td></tr><tr><td>回复效果</td><td>未通过；新技能候选未采用为默认</td></tr><tr><td>部署</td><td>没有推送发布、切换测试服务或修改1.0正式接待</td></tr></table>
<h2>7. 接下来的验收门槛</h2><ol>
<li>保留这次证明有效的数据链路修复；接待方法失败候选归档，不把所有改动打包宣布有效。</li>
<li>把剩余失败分为客户事实误记、计算结果过度推演、当前问题与推进节奏三类。下一项改变必须说明解决哪一类、使用哪个对照，不能继续追加禁止句后原样大批重测。</li>
<li>先用真实失败的固定前缀验证变更，再做自身回复接续的完整会话。遇到客户指代依赖旧 AI 回答时标记分支不一致；不能把不合理续接当成自然效果。</li>
<li>关键失败消除后，才解锁未见保留集、40独立场景及语言配额、六类风险三次重复、双会话与后台30分钟观察。当前余额不足以承诺完成这一整套付费验收。</li>
<li>效果门槛未通过不切换默认版本。通过后再按项目部署规范做浏览器、入口、资源、API及同机保留功能验收。</li></ol>
<h2>8. 可追溯文件</h2><p>工程：<code>beta/context.py</code>、<code>beta/catalog.py</code>、<code>beta/catalog_service.py</code>、<code>beta/providers.py</code>、<code>frontend/src/ToolResult.tsx</code>。可复现脚本：<code>scripts/*causal*20261209.py</code>、<code>qualified_replay_20261209.py</code>、<code>method_replay_20261209.py</code>。</p>
<p>受保护证据位于 <code>private/causal-20261209/</code>：来源快照与哈希、冻结配置、完整回放、实际请求（不含凭据及内部推理）、来源审核、全量测试 XML、费用结算、逐项汇总。原始客户记录和模型凭据不提交Git，也不放入本报告。</p></main></html>'''
    target = ROOT/'docs/causal-quality-20261209.html'
    target.write_text(document,'utf8')
    output = ROOT.parent/'outputs/causal-quality-20261209'
    output.mkdir(exist_ok=True)
    (output/'2.0改造与真实对话验证报告.html').write_text(document,'utf8')
    print(json.dumps({'report':str(target),'runs':len(runs),'submissions':result['customer_turn_submissions'],
        'diagnostic_probes':len(checkpoints),'quality_gate':'failed','cost_cny':settlement['known_cost_cny']},ensure_ascii=False))


if __name__ == '__main__': main()
