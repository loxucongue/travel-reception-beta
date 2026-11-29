"""Export the actual frozen rehearsal configuration and explain it to operators."""
import argparse
import html
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main(job_id, example_jobs=()):
    with sqlite3.connect((ROOT/'private/real-acceptance.db').as_uri()+'?mode=ro', uri=True) as db:
        job = json.loads(db.execute('select payload from jobs where id=?', (job_id,)).fetchone()[0])
        snapshot = json.loads(db.execute('select payload from records where id=?', (job['release_id'],)).fetchone()[0])
        cases = [json.loads(r[0]) for r in db.execute("select payload from records where kind='evaluation_case' and owner=? order by created_at", (job_id,))]
        for example_job in example_jobs:
            cases.extend({**json.loads(r[0]), 'example_job':example_job} for r in db.execute(
                "select payload from records where kind='evaluation_case' and owner=? order by created_at", (example_job,)))
    cfg = snapshot['config']
    from beta.catalog_runtime import prompt
    graph = snapshot['catalog']
    out = ROOT/'docs/framework-20261129'
    out.mkdir(parents=True, exist_ok=True)
    export = {'release_id':job['release_id'], 'digest':snapshot['digest'],
              'trial_only':snapshot['trial_only'], 'model_spec':snapshot.get('model_spec'), 'configuration':cfg,
              'tools':snapshot['tool_contracts'],
              'system_prompts':{mode:prompt(snapshot,mode) for mode in cfg['modes']},
              'route_example':next(e for e in graph['entities'] if e['id']=='peach_11d_2027')}
    (out/'actual-configuration.json').write_text(json.dumps(export, ensure_ascii=False, indent=2), encoding='utf8')
    def pre(value):
        return '<pre>'+html.escape(value if isinstance(value,str) else json.dumps(value, ensure_ascii=False, indent=2))+'</pre>'
    def table(headers, rows):
        return '<table><thead><tr>'+''.join('<th>'+x+'</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+x+'</td>' for x in r)+'</tr>' for r in rows)+'</tbody></table>'
    tools = table(['工具','模型为什么会用','程序做什么'], [
        ['search_catalog','客户没选线路，或要找草原、桃花等方向','按对象类型、别名、词面与明确条件检索；返回候选和覆盖范围。不是另一个判断意图的模型。'],
        ['read_catalog','需要某条线路、某项服务的具体依据','读取相关维度、条件与来源；不会因为模型问得肯定就把未知变成已知。'],
        ['compare_options','客户在几个选项间犹豫','并列产品事实和未知项；推荐谁、怎样解释由主模型决定。'],
        ['load_skill','需要参考比较、启发兴趣、规划、顾虑承接方法','返回指定技能正文；没有另一个技能Agent。'],
        ['quote','已经有足够报价条件','按对客价格、日期、人数、儿童等计算；不返回内部结算价。'],
        ['calculate_dates','需要比较明确日期','计算日期差；不替客户把“12月”解释成12月1日。'],
        ['revise_plan / check_plan','客户要方案或修改局部','保存参考方案并检查已知约束；未知交通、房态不算已确认，不做真实预订。'],
        ['present','用卡片展示推荐、比较或行程更清楚','程序填入资料字段，模型写推荐理由；这只在演练界面展示。'],
        ['update_trip','客户提供或更正需求','要求客户消息来源，记录已知、未定、拒答或推测；程序不判断句子的意思。'],
        ['update_communication','客户提供联系方式或表达联系偏好','记录留资状态、是否愿意换平台、是否允许主动联系。'],
        ['schedule_followup / wait','值得以后再评估，或这次没有新的帮助','调度器控制时间、版本和权限；模型决定到期是否值得说话。'],
        ['handoff','确实需要顾问核实或承接','记录演练交接及模型选择的客户解释；不通知真实顾问。']])
    layers = table(['层','保存什么','业务修改示例'], [
        ['公共身份','你是谁、服务目标、依据原则','把顾问定位为帮助客户选旅行方向并推进继续沟通；不要写具体酒店价格。'],
        ['服务模式','销售目标、联系邀请权限、回复风格','销售模式主动争取联系；原平台模式继续在原平台服务。语言切换不改变模式。'],
        ['技能','怎样比较、启发兴趣、解释价值、承接犹豫','“先给客户一个具体方向，再解释继续沟通有什么帮助”，而非“出现先看看就必须要微信”。'],
        ['产品资料','地区、线路、体验、逐日模块、权益和条件','改9日线路的住宿，就修改这条线路对应事实，不复制到公共提示词。'],
        ['执行政策','工具权限、时间、费用、版本、取消、幂等','禁用报价后同步移除报价工具；不通过关键词否决客户选择。'],
        ['发布版本','以上配置的固定组合','改草稿→编译演练→看对话→审核版本；旧会话不偷偷切到新资料。']])
    data = table(['对象','主要字段','重要含义'], [
        ['目的地 / 体验','多语言名称、别名、亮点、地区、来源、关联线路','“喜欢湖泊”可以先找到体验，再关联整条线路。'],
        ['线路','供应商、目的地、名称、天数、起终点、事实、模块、素材、价格引用、来源版本','一条线路是一条数据，不是一段执行代码或独立工具。'],
        ['事实','字段、内容、适用产品/供应商/模式、有效期、内外部可见性、来源、状态','酒店、权益等在这里维护；不能靠营销案例覆盖产品事实。'],
        ['行程模块','时长、游览内容、住宿、交通、独立销售与组合条件','能抽出某一天，不代表能单独卖或任意拼接。'],
        ['价格','币种、单位、日期、人数、团型、儿童条件、计算依据、对客/内部','模型选择查哪条；程序算数。缺儿童价就返回缺项。'],
        ['素材','文件、地点、季节、关联对象、权限、来源','模型选素材，程序展示现有文件；不会凭空生成准确的景点图。']])
    page = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>旅游接待2.0：实际运行与业务配置说明</title><link rel="icon" href="data:,">
<style>body{font:16px/1.8 system-ui,sans-serif;background:#f3f6fa;color:#203146;margin:0}main{max-width:1080px;margin:auto;background:white;padding:36px}h1,h2{line-height:1.4}h2{margin-top:36px;border-top:1px solid #dde5ef;padding-top:20px}table{border-collapse:collapse;width:100%}th,td{border:1px solid #dce4ed;padding:11px;text-align:left;vertical-align:top}th{background:#edf4fb}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f7fa;padding:16px;font-size:13px}.note{background:#eaf3ff;border-left:4px solid #3978ba;padding:15px}.flow{font-size:19px;line-height:2;padding:22px;background:#edf8f3}details{border:1px solid #dae3ed;padding:13px;margin:14px 0}summary{cursor:pointer;font-weight:600}a{color:#2464a0}@media(max-width:650px){main{padding:15px}table{display:block;overflow:auto}th,td{min-width:150px}td:last-child,th:last-child{min-width:260px}}</style><main>
<h1>旅游接待2.0：一句客户消息进来，实际发生什么</h1>
<p class="note">2026-11-29 · 对应实际演练版本，不是理想架构图。当前使用测试资料、无真实发送/预订/付款。框架运行与回复效果是两项验收；这份说明不代表质量已经全部通过。</p>
<h2>1. 核心：一个顾问模型，按需循环</h2>
<div class="flow">客户消息 → 保存原文与会话版本 → 装配上下文 → 主模型<br>主模型可直接回答，也可选择工具 → 程序返回结果 → 同一主模型继续判断<br>最终回复／展示／参考方案／模拟交接 → 保存实际结果 → 后台摘要</div>
<p>理解需求、语言、地区、顾虑与下一步，是主模型在同一次接待中的判断，不是先串行调用四五个分类模型。调用工具之后通常再次请求同一个模型，让它看到结果再回答；如果还需要查资料，可以继续调用，不固定为“两次模型调用”。当前默认最多8个工具可用的模型轮次，仍受时间与费用限制；没有工具需要时，一次就能回答。</p>
<p>“模型思考”不等于必须开启供应商的长推理模式。实际演练的推理档位与生成预算见下方配置；这些是供应商和执行参数，不是客户交流流程。不会记录或展示完整内部思维链，只保留工具、来源、实际结果和必要说明。</p>
<h2>2. 它每轮到底看到什么</h2>
<p>公共身份与目标、当前服务模式、技能目录和工具说明；最近40条消息；有来源的本次需求、沟通状态、参考方案；有效摘要以及同一发布版本下近期取得的资料结果。历史原文保留，输入不是无限塞入全部历史。</p>
<p>需求、摘要、此前资料目前作为带明确标记的运行数据附在系统上下文；本轮客户消息使用user角色，本轮工具结果使用tool角色。不会把“工具说了某句话”当成“客户表达了这个偏好”。这属于设计与数据约束，语义是否理解正确仍需真实测试。</p>
<h2>3. 提示词、技能、资料、工具怎样分工</h2>'''+layers+'''
<p>默认技能是 contact（联系邀请）、discovery（发现需求）、comparison（比较）、planning（规划）、consultation（答疑与推进）。先给模型目录与摘要；模型需要时调用 load_skill 读取正文。简单问题不必先读技能，技能也不是强制流程。</p>
<p>“西藏每条线路一个小技能”不是当前设计。线路事实放目录，必要的西藏沟通方法可以做有范围的技能。“台湾客户接待”可以保存称呼、表达习惯和有依据的经验，但目前没有自动按国籍选技能的路由器；模型根据客户明确表达选择适合的方法，不能从繁体中文推定台湾身份。也没有另一个台湾模型。</p>
<h2>4. 当前工具清单</h2>'''+tools+'''
<p>工具结果区分成功、不适用、资料不足和技术失败。模型可以解释缺项、换一种查询、问一个问题或转顾问；不是全部错误都自动转人工。独立只读工具可并行，写需求、改方案等操作按顺序提交并检查会话版本。</p>
<h2>5. 线路怎样配置</h2>'''+data+'''
<p>地区规则、供应商条款、产品条件、服务模式按明确范围关联。不是“产品规则永远覆盖地区规则”这种暗中优先级；明确例外通过 replaces 指定替代关系，冲突在编译时暴露。权限限制由程序执行，方法指导交给模型。模型读某条线路时一起获得该对象的适用条件。</p>
<h2>6. 客户保存哪些信息</h2>
<p>本次旅行保存目的地、日期、人数、同行构成、天数、预算、兴趣、顾虑、当前优先事项、已选线路；每条需求带客户原文来源与状态。推荐、讨论与已选不能混为一谈。客户说“我问问珠峰”不等于选珠峰；“日期没想好”应保存为未定，后面不用当作漏填反复问。</p>
<p>沟通状态分开保存：愿意在哪个平台聊、是否提供联系方式、是否同意主动联系。客户声称已加，不等于顾问确认加上。已邀请过目前主要依据实际对话历史判断，不声称存在独立完整的邀请转化追踪系统。语言由对话决定，销售/原平台模式由演练选择决定。</p>
<h2>7. 用一个例子理解（以下是期望演示，不冒充实测原话）</h2>
<p><b>客户：</b>“我们从台湾来，想去西藏，但还没想好怎么玩。”</p>
<ol><li>程序保存这句话，读取当前销售模式和已有对话。不会因为“台湾”硬切到一个特殊流程。</li><li>主模型可以先 load_skill(discovery)，也可以直接 search_catalog 查询西藏线路与体验。是否要工具、查询什么，由它决定。</li><li>比如它选择了解桃花方向，再 read_catalog 读取桃花相关亮点、月份和天数。程序返回配置事实，不替它决定客户要9日还是11日。</li><li>它可以 present 一张有依据的推荐卡，并解释：“可以先从桃花和湖泊方向看看，是否加入珠峰会影响天数。”然后自然邀请：“方便加您常用的LINE或WhatsApp吗？我可以按您喜欢的方向整理行程供您比较。”具体措辞不是固定模板。</li><li>客户说“先在这里聊”，模型继续答疑，并可调用 update_communication 记录原平台偏好。程序不会把拒绝换平台当成拒绝服务。</li><li>客户改口“九天，不去珠峰”，模型按新需求查9日产品；保存需求时引用这句客户消息，不能靠旧推荐把客户又改回11日。</li></ol>
<p>同样的工具可以服务不同目的地与客户群体：新增产品数据与必要的方法即可。当前完整资料和重点测试仍是西藏；其他目的地的实际接待效果没有因此自动通过验收。</p>
<h2>8. 业务之后改哪里</h2>
'''+table(['想改变什么','修改位置','目前的操作边界'],[
    ['更积极但不冒犯地要联系方式','销售模式目标、沟通方法、优秀案例','已有普通表单；不改线路内容来塞入全局索资指令。'],
    ['回复长短、称呼和语气','模式 response_style、身份和技能','身份/目标/技能有表单；部分高级字段仍在高级配置中，不能说所有维护已完全零JSON。'],
    ['某线路改酒店、权益或团期','对应产品事实与价格条件','先草稿、范围与来源核对、演练，再编译版本；本轮测试假设不会改原始文件。'],
    ['新增线路或景点','目录对象及关联','沿用通用查询工具，不写新的选线分支。'],
    ['台湾客户更习惯的沟通方式','适用范围清楚的技能或案例','不维护“台湾人都怎样”的硬画像，不覆盖客户明确偏好。'],
    ['某次回复不好','对话标注：问题、期望、范围','后台生成候选并评测，人工决定采用；代码问题进入开发，不自动执行代码。']])+'''
<h2>9. 怎样判断它真的更好</h2>
<p>同时看完整对话、可见卡片、工具结果、保存的需求和费用耗时。是否主动提供方向、邀请是否有具体帮助、拒绝后是否继续服务，比有没有出现“微信”两个字更重要。自动评分不能替代逐句复核。本次最终状态和费用另见运行结果文件；未完成的全量验收不能被几个成功例子替代。</p>
<h2>10. 实际配置与可复查对话</h2>
<p>版本 '''+html.escape(job['release_id'])+'''；<a href="actual-configuration.json">下载实际配置、全部工具参数及桃花11日数据样例</a>。</p>
<details><summary>实际身份、模式与技能正文</summary>'''+pre(cfg)+'''</details>'''
    page += '<details><summary>实际拼装后的公共提示词（销售模式，不含客户私有上下文）</summary>'+pre(export['system_prompts']['sales'])+'</details>'
    page += '<p>以下原文包含不同阶段的测试候选，不代表同一版本的完整验收。自动评分和人工判断需分开查看；尤其关注过长、重复邀请和超出资料的概括。</p>'
    for case in cases[:4]:
        page += '<details><summary>实测 '+html.escape(case['case_id'])+'（原样保留，含失败）</summary>'
        for turn in case['dialogue']:
            page += '<b>客户</b>'+pre(turn['input'])+'<b>模型回复</b>'+pre(turn.get('output') or '[无文字回复]')
            page += '<b>实际调用</b>'+pre([{'name':t['name'],'arguments':t.get('arguments'),'status':t.get('result',{}).get('status')} for t in turn.get('tool_evidence',[])])
        page += '</details>'
    page += '<p>源码对应：beta/catalog_runtime.py、catalog_actions.py、catalog_release.py、catalog_service.py、catalog_execution.py、context.py、learning.py；业务表单 frontend/src/Editors.tsx。</p></main></html>'
    (out/'index.html').write_text(page, encoding='utf8')
    print(str(out/'index.html'))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--job', required=True)
    parser.add_argument('--example-job', action='append', default=[])
    args = parser.parse_args()
    main(args.job, args.example_job)
