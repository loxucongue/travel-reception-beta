"""Export the current trial configuration and contracts without model credentials."""
import ast
import hashlib
import html
import json
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from beta.catalog_actions import CONTRACTS,PURE_READS
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog_runtime import system_text
from scripts.lifecycle_catalog import lifecycle_catalog


def main():
    graph,_=lifecycle_catalog()
    cfg=default_configuration('current-operation-documentation');cfg['provider']='flash'
    release=compile_catalog_release(cfg,graph,trial=True)
    cfg=release['config']
    tools={name:{'description':CONTRACTS[name][1],
        'arguments':CONTRACTS[name][0].model_json_schema(),
        'parallel_read':name in PURE_READS} for name in cfg['tools']}
    files=['beta/catalog_runtime.py','beta/catalog_release.py','beta/catalog_actions.py',
        'beta/catalog_execution.py','beta/context.py','beta/memory.py','beta/learning.py',
        'beta/evaluation.py','beta/structured.py','beta/worker.py','beta/providers.py','beta/catalog.py',
        'beta/catalog_service.py','beta/quote_presentation.py','beta/party_composition.py','beta/tool_failures.py',
        'beta/supplement_quotes.py','beta/evaluation_evidence.py','beta/evaluation_money.py']
    prompt_sources={}
    for filename in ['beta/memory.py','beta/learning.py','beta/evaluation.py','beta/structured.py']:
        source=(ROOT/filename).read_text(encoding='utf8');tree=ast.parse(source)
        statements=[]
        for node in ast.walk(tree):
            targets=node.targets if isinstance(node,ast.Assign) else [node.target] if isinstance(node,ast.AugAssign) else []
            if any(isinstance(t,ast.Name) and t.id in ('system','prompt','ASSESSMENT_PROMPT') for t in targets):
                statements.append({'line':node.lineno,'source':ast.get_source_segment(source,node)})
        prompt_sources[filename]=sorted(statements,key=lambda x:x['line'])
    document={'scope':'Current local Beta configuration; no credentials, customer events or model calls. Static system prompts omit per-conversation runtime context.',
        'source_commit':subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip(),
        'authorized_model':'deepseek-flash','configuration':cfg,'tools':tools,
        'static_system_prompts':{mode:system_text(release,mode,{}) for mode in cfg['modes']},
        'background_prompt_source':prompt_sources,
        'source_files':{f:hashlib.sha256((ROOT/f).read_bytes()).hexdigest() for f in files}}
    output=ROOT/'docs/flash-hardening-20261205';output.mkdir(parents=True,exist_ok=True)
    (output/'current-operation.json').write_text(json.dumps(document,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    def details(label,value):
        return '<details><summary>'+html.escape(label)+'</summary><pre>'+html.escape(value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,indent=2))+'</pre></details>'
    descriptions={'calculate_dates':'计算日期间隔或前后推日期，不替客户决定出发日。',
        'check_plan':'核对参考方案的时长、衔接和已知条件，列出资料缺项。',
        'compare_options':'比较客户关注的差异，分别返回共有、不同和未知资料。',
        'handoff':'记录演练交接和必要的对客说明，停止后续自动动作，不发送真实顾问通知。',
        'load_skill':'读取适用接待方法，产品事实仍从产品库查询。',
        'present':'展示推荐、比较、方案、有序图文介绍或本会话报价记录；报价金额和条件由记录填入，客户新消息、需求或日期变化后需重新核对。局部展示由模型选择关联素材，保存实际展示进度。完整展示留在页面与执行记录，模型本轮收到准确的展示回执；进一步事实仍用read_catalog/quote读取。',
        'quote':'当前客户报价绑定已记录的成人/儿童与总人数；独立条件查询用reference并明确不是本组报价。没有适用报价或参考时，结果类型为unpriced，保留缺项，不能当作已知成人部分加未知儿童费用。supplements可按已审核条款ID与数量计算团费加所选费用，核对价格关联、日期、币种与人数；没有计算结果不代表费用为零。计算情形不确认房间或拼房。',
        'read_catalog':'默认返回概览、可查维度与介绍包；按dimensions取当前问题所需事实，或明确用complete读取全量资料。概览省略内容不代表服务不存在。',
        'read_history':'读取本会话较早原话，不能跨客户查询，也不把旧AI答复当产品依据。',
        'revise_plan':'建立或局部修改参考方案，不等同于订位或承诺组合可售。',
        'schedule_followup':'安排后续评估时机；到期仍由模型判断是否值得跟进。',
        'search_catalog':'从模糊或明确需求寻找目的地、体验、模块、线路和知识候选。',
        'update_communication':'按客户原话记录渠道偏好、拒联和联系方式状态；不会把AI自己发出的邀请记作客户事实。',
        'update_trip':'保存带客户原话依据的需求、未定信息和更正。composition用成人数、儿童数、年龄及房间需求的结构化局部更新，不按年龄推定供应商收费类别。duration用duration_details同时保存天数或范围，以及含往返总时长、当地行程时长或范围未说明；不再用裸数字表达完整时长需求。',
        'wait':'结束当前主动动作并等待，不强制追加一句邀联。'}
    assert set(descriptions)==set(tools)
    rows=''.join('<tr><td><code>'+html.escape(name)+'</code></td><td>'+html.escape(descriptions[name])+'</td><td>'+('独立只读，可并行' if item['parallel_read'] else '由会话执行器处理；写入按序校验')+'</td></tr>' for name,item in tools.items())
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>当前接待如何运行</title>
<style>body{font:16px/1.8 system-ui;background:#f4f6fa;color:#23344a;margin:0}main{max-width:1100px;padding:30px;margin:auto;background:white}h1,h2{line-height:1.45}table{border-collapse:collapse;width:100%}td,th{border:1px solid #d4deea;padding:10px;vertical-align:top;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f3f6fa;padding:16px;font-size:13px}details{margin:15px 0}summary{cursor:pointer;font-weight:600}aside{background:#fff3d6;padding:16px}a{color:#165ca5}@media(max-width:700px){main{padding:16px}table{display:block;overflow:auto}}</style><main>
<h1>当前AI如何接待：一个主循环，按需调用能力</h1><p>2026-12-06 · 当前本地Beta候选说明。不是线上已部署版本，也不是Flash效果已通过的证明。</p>
<aside>主接待、摘要、学习、评分均限定DeepSeek Flash。项目宪法与部署规范是开发约束，不整篇注入对客提示。模拟测试只验证执行，真实模型效果须另行验收。</aside>
<p>下方导出的是当前代码的默认配置。方法实验分别冻结自己的配置与对话，没有自动替换默认方法；完整介绍与附加费用方法的对照结果见<a href="../flash-hardening-20261206/party-binding.html">12月6日实验报告</a>。</p>
<h2>用一位客户串起来</h2><p>以下是解释实现方式的示例路径，不是已经通过的真实对话：客户说“想了解桃花11日，我们两位，日期还没定”。</p>
<ol><li><strong>保存原话并建立本轮任务。</strong>保留消息ID、会话版本与发布版本。客户补话或顾问接管后，旧执行结果必须重新核对权限和版本。</li>
<li><strong>准备Flash输入。</strong>组合身份与目标、服务模式、有效规则、基础技能、最近对话、带来源的需求、已展示与联系方式状态，以及仍适用的已查资料。不会先让另一个模型固定分类一遍。</li>
<li><strong>Flash决定下一步。</strong>它可以直接回答，也可以查桃花11日详情。需要额外接待方法时调用load_skill；不要求每条消息先加载全部技能。自动关联只看本轮已成功的具体动作：present(kind=introduction)关联介绍方法，普通报价展示不关联；revise_plan/check_plan关联规划，普通日期计算不关联。历史工具名不会让方法一直自动生效，模型主动读取的方法仍可复用。触发配置只能引用工具及其声明的枚举操作，不接受客户关键词或产品ID匹配。</li>
<li><strong>程序执行模型选择的能力。</strong>read_catalog返回资料、适用范围与未知项；若需要了解日期区间报价，quote按配置计算。日期未定保持未定，不替客户选一天。</li>
<li><strong>Flash读工具结果后继续判断。</strong>确实需要完整介绍时选择present的introduction；程序按顺序展示图文并保存完成进度。仅询价或比较时，模型可先回答局部问题。</li>
<li><strong>继续咨询与邀联。</strong>模型结合问题、顾虑和真实沟通历史，说明可提供的具体帮助，判断是否邀请联系方式。普通文字邀请目前仍依靠对话原文识别，没有可靠的独立邀请完成字段；重复邀联仍是未通过项。拒绝换平台后仍可正常回答。推荐线路不是报名，提供联系方式也不是已经加上好友。</li>
<li><strong>保存已完成结果。</strong>更新需求须引用客户原话；回答和工具执行分别记录。长对话摘要放后台，客户已更正导致版本变化时，过期摘要不能覆盖新状态。</li></ol>
<p>模型调用次数随任务变化：可以一次直接答复，也可能查资料后再调用一次，复杂任务可继续调用工具。没有固定“第一次分类、第二次回答”的流水线。记录输入、输出、工具、依据及必要说明，不要求保存完整内部思考过程。</p>
<p>quote在人数、儿童或团型未定时可返回带适用条件的价格档位，不替客户填确定值、不计算虚假的客户总价。只有条件齐全时才做对应计算。模型仍可能转述错误，工具正确不等于最终答案正确。</p><h2>上下文如何保存和压缩</h2><table><tr><th>内容</th><th>当前处理</th></tr>
<tr><td>原始历史</td><td>数据库完整保留；本轮默认提供最近40条原始消息，早期内容可通过read_history分页读取。历史助手说过的话不是产品事实依据。</td></tr>
<tr><td>客户需求与沟通状态</td><td>人数、日期范围、出发地与目的地分别保存；时长保存天数或范围及whole_trip（含往返）、local_itinerary（当地行程）、unspecified（未说明）。范围由模型理解客户原话，程序不做关键词判定。规划会保留该范围，并明确尚未核实行程两端与出发地之间的交通；线路天数不等于完整旅程可行性。偏好、未定、更正与来源分开；客户拒联、提供联系方式、确认加上及人工控制独立记录。普通文字邀联从实际回复历史判断。</td></tr>
<tr><td>资料缓存</td><td>按当前问题及版本恢复查询结果和已展示的产品依据，正文容量16000字符。成功查询，以及已完成查询中的资料不足、不适用和冲突都保留；同参数取最新结果，技术或权限失败不当作产品证据。这样不会只记住旧成功报价而忘掉后来的资料缺口。展示来源只保留程序填入的事实，模型推荐理由不会成为产品证据；分段介绍保留各段，过期或容量不足时提示重新读取资料，不重发介绍。比较结果保留关键共有/差异、未知与依据；省略逐日细节时给出重查入口。该容量不是整轮模型输入长度。</td></tr>
<tr><td>摘要</td><td>累计40条消息后具备生成条件，距上次摘要至少增加20条才安排。只总结客户原话，保留来源；新消息和需求更正优先。摘要无法替代报价、实际展示或交接记录。</td></tr>
<tr><td>执行记录</td><td>图文介绍、报价、参考方案、联系与交接按实际提交记录读取；不靠模型自称“已经发过”确认完成。</td></tr></table>
<p>同一请求内完全相同的大段工具值可用引用表示；来源、条件和未知项保留，原始执行记录不压缩改写。局部查询按所需维度返回，未返回的素材及费用条件明确标出并可再次读取。普通文字回复是否已邀联，当前仍主要由模型结合实际历史判断，没有独立的每次邀请意图字段；不能把此项说成已完成的结构化邀联追踪。</p><h2>产品与规则怎样配置</h2><p>目的地、体验、模块、标准线路、价格、素材和介绍包是资料对象，不是一条线路一个工具。线路保存供应商/版本、模块关联、带来源事实、范围和未知项；价格独立保存币种、计价单位、日期/人数/团型条件、计算及参考价待确认项；介绍包保存有序文字事实引用与图片引用。</p>
<p>全局、供应商、地区、产品及服务模式条件编入同一冻结发布版本。公共方法进入公共指令；产品范围方法从本轮成功读取、比较、报价或展示的对象，以及没有新对象时已明确选择的产品，解析到当前方法区。正文只来自冻结的已批准规则，工具返回的任意文字不会升级成指令。加载范围不等于条件已经满足，模型仍判断客户是否在询价、比较、选线或提出例外。程序执行明确权限、范围、有效价格、版本与计算。冲突需要审核，不能靠文档先后顺序静默覆盖。语言影响表达，不自动切换销售/原平台模式，也不能据语言推断国籍或导游服务语言。</p>
<h2>有哪些工具与技能</h2>'''
    page+=f'<p>当前默认启用{len(tools)}个通用工具、{len(cfg["skills"])}项基础技能；本次配置另有{len(cfg.get("scoped_methods",{}))}项限定范围方法。数量不是效果指标。</p>'
    page+='<p>展示回执候选把“给客户看”与“供模型查事实”分开：展示没有改变原始图文或报价，失败结果保留具体原因；模型收到成功范围、是否完整及已展示状态。后续需要事实时仍可查询，下一轮可从原执行证据恢复资料。它不是回复删改器，也不能证明模型不会说错。实际效果见本批测试记录。</p>'
    page+='<table><tr><th>工具</th><th>实际契约说明</th><th>执行方式</th></tr>'+rows+'</table>'
    page+=details('基础技能完整正文',cfg['skills'])+details('限定范围方法',cfg.get('scoped_methods',{}))
    page+='''<h2>完整提示与技术配置</h2><p>下面直接来自当前配置及提示构造函数，不是重新编写的一套话术。静态版本未放入真实客户上下文；后台提示以源码表达式显示，实际执行还会附带输入、字段结构及校验反馈。</p>'''
    for mode,prompt in document['static_system_prompts'].items():page+=details(mode+'模式：静态系统提示',prompt)
    page+=details('完整配置（无模型密钥）',cfg)+details('工具参数结构',tools)+details('摘要、学习与评测提示来源',prompt_sources)
    page+='''<h2>业务反馈怎样改进</h2><p>业务维护产品事实、权益、适用范围、介绍顺序、素材及接待方法；管理员维护模式和执行权限。标注会冻结当时版本：资料错误形成对应事实候选，方法问题修订技能/案例，上下文和程序缺陷形成开发任务。候选先测试、再人工审核发布，旧版本保留；不能将一次差评直接变成全局禁止句。基础技能也可按标注服务模式替换：销售模式的咨询方法更新不会改动原平台模式；再次修改替换同一条有效方法，停用后恢复基础方法。</p>
<p>局部素材选择已通过真实中英文三轮及浏览器验证；同一比较结果从自动附33张图片改为默认无图片，客户要求房间和卫生间时再由模型选择对应两张。阿里住宿已将D7无供氧多人间与其他住宿安排合为同一条事实，介绍与答疑共用；首轮中英文不再出现“全程供氧”，但仍有把“不保证”说成“不可能”的问题。尝试将邀请变为独立完成动作后，模型仍在普通回复重复邀请，因此该动作已撤回，不属于当前工具。资料、工具有效不代表最终回答全部准确；详细测试、费用和未完成项见<a href="followup-review.html">本批复核记录</a>。完整生命周期质量门槛、全量覆盖及测试服务器发布仍未完成。</p>
<p><a href="current-operation.json">机器可读配置、完整契约与源码哈希</a> · <a href="../flash-hardening-plan-20261204.html">阶段计划</a> · <a href="observation-final.json">本地30分钟运行证据</a></p></main></html>'''
    (output/'current-operation.html').write_text(page,encoding='utf8')
    assert set(tools)==set(cfg['tools']) and len(document['static_system_prompts'])==len(cfg['modes'])
    class Links(HTMLParser):
        def handle_starttag(self,tag,attrs):
            if tag!='a':return
            href=dict(attrs).get('href','')
            if href and not href.startswith(('http:','https:','#')):
                assert (output/href.split('#')[0]).is_file(),href
    Links().feed(page)
    checks=[{'path':f,'matches':hashlib.sha256((ROOT/f).read_bytes()).hexdigest()==sha}
            for f,sha in document['source_files'].items()]
    assert all(c['matches'] for c in checks)
    verification={'candidate_commit':document['source_commit'],'checked_at':datetime.now(timezone.utc).isoformat(),
        'source_files':checks,'tools':len(tools),'skills':len(cfg['skills']),'paid_calls':0,
        'html_relative_links_valid':True,'scope':'Static default-configuration export and relative links only; not a deployed release, method experiment adoption or new browser acceptance'}
    (output/'current-operation-verification.json').write_text(json.dumps(verification,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
    print(json.dumps({'tools':len(tools),'skills':len(cfg['skills']),'scoped_methods':len(cfg.get('scoped_methods',{})),
        'paid_calls':0,'output':str(output/'current-operation.html')},ensure_ascii=False))


if __name__=='__main__':main()
