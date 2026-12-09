"""Local acceptance report, with paid traces separated from synthetic load."""
import json,sqlite3,html,shutil,hashlib,subprocess,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
P=ROOT/'private/e2e-20261209';B=ROOT/'output/playwright/e2e-20261209'
OUT=Path('E:/ai_code/outputs/e2e-rehearsal-20261209');OUT.mkdir(parents=True,exist_ok=True)
def read(name):return json.loads((P/name).read_text('utf8'))
def esc(x):return html.escape(str(x))
db=sqlite3.connect(P/'acceptance.db');db.row_factory=sqlite3.Row
records=[{**dict(r),'payload':json.loads(r['payload'])} for r in db.execute('select * from records order by created_at,id')]
jobs=[{**dict(j),'payload':json.loads(j['payload']),'result':json.loads(j['result'])} for j in db.execute('select * from jobs order by created_at,id')]
budget=read('settlement.json');soak=read('soak/report.json');http=read('http-acceptance.json');learning=read('learning-retest.json');background=read('background-acceptance.json')
browser=json.loads((B/'browser-checks.log').read_text('utf8').split('### Result\n',1)[1].split('\n###',1)[0])
image_checks=json.loads((B/'image_recovery.log').read_text('utf8').split('### Result\n',1)[1].split('\n###',1)[0])
soak['workload_correction']='CurrentProbe actually exercises read_catalog, compare_options and first-turn introduction; quote is NOT in this load provider. The inherited workload string is not evidence of quote coverage.'
customer=[r for r in records if r['kind']=='message' and r['payload']['role']=='user' and not r['payload'].get('fixture_import')]
answers=[r for r in records if r['kind']=='message' and r['payload']['role']=='assistant' and r['payload'].get('actor')!='advisor' and not r['payload'].get('fixture_import')]
times=sorted(j['result']['total_seconds'] for j in jobs if j['kind']=='reception' and j['status']=='completed' and j['result'].get('total_seconds') is not None)
def percentile(v,p):return round(v[min(len(v)-1,int((len(v)-1)*p))],2) if v else None
reg=ET.parse(P/'final-regression.xml').getroot();suite=reg if reg.tag=='testsuite' else reg.find('testsuite')
summary={'scope':'Local authenticated HTTP/browser + real worker + Flash; SQLite; no deployed server or external channel',
 'customer_messages':len(customer),'ai_replies':len(answers),'real_response_seconds':{'sample':len(times),'p50':percentile(times,.5),'p95':percentile(times,.95),'max':max(times)},
 'regression':dict(suite.attrib),'budget':budget,'browser_checks':browser,'image_recovery':image_checks,
 'api_checks':http['checks'],'gates_and_assets':read('gates-and-assets.json'),'restart':{k:v for k,v in read('restart-check.json').items() if k not in ['events','state']},
 'quality_accepted':False,'business_review':'not_performed','deployed':False,'soak':{k:v for k,v in soak.items() if k not in ['samples','latencies','source_files']}}
(P/'final-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
for name in ['desktop.png','mobile.png']:shutil.copy2(B/name,OUT/name)
parts=['''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>2.0 全链路仿真验收 · 12月9日</title><style>
body{font:16px/1.65 system-ui,sans-serif;background:#f2f5f8;color:#18304a;margin:0}main{max-width:1120px;margin:auto;padding:36px 24px}h1{font-size:32px;line-height:1.3}h2{margin-top:36px}section,.box{background:white;border:1px solid #d9e2eb;border-radius:12px;padding:20px;margin:16px 0}.warn{border-left:5px solid #c56525}.good{border-left:5px solid #218579}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #dce3ea;padding:10px;text-align:left;vertical-align:top}th{background:#eaf0f6}.user{background:#edf7f4;padding:12px;border-radius:8px}.answer{white-space:pre-wrap;padding:14px;border-left:3px solid #8aa5be}.meta{color:#657b90;font-size:13px}summary{cursor:pointer;font-weight:600}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px}img{max-width:100%;border:1px solid #dae2ea}.shots{display:grid;grid-template-columns:2fr 1fr;gap:16px}a{color:#17685f}@media(max-width:650px){main{padding:20px 12px}.shots{display:block}table{display:block;overflow:auto}h1{font-size:25px}}</style><main>
<p class="meta">2026-12-09 · 独立本地 Beta · DeepSeek Flash · 未向客户发送 · 未部署</p><h1>全链路可运行，回答质量仍未达标</h1>
<section class="warn"><b>本轮不判定为最终验收通过。</b>浏览器、API、模型、工具、任务和持久化已串联测试，发现并修复页面恢复、图片恢复及学习输出额度问题；同时保留了翻译改变住宿等级、时间推断和反复解释内部资料缺口等质量失败。没有更换正式接待或测试服务器默认版本。</section>''']
parts.append(f'<section><b>{len(customer)}条实际提交的客户消息 · {len(answers)}条AI回复 · {len(jobs)}个任务记录</b><p>其中北京 #1216 按真实客户顺序完整回放8轮；#1270 在页面验证前2轮；江南5轮为明确标记的测试员续聊，另含接管竞态与定时器探针。另导入前次 #1248 的40条回放消息验证摘要，不把这些种子消息计入本轮真实调用数。不代表全量客户或40场景最终验收。</p></section>')
parts.append('<h2>本轮怎样测</h2><table><tr><th>部分</th><th>执行与结果</th><th>边界</th></tr>')
rows=[('真实接待','登录页面发送真实问题；实际API入队、Flash调用工具、回复与状态持久化。江南介绍30项、17张图片实际加载。','以12月业务资料回答历史客户问题；原回答只用于对比，不作为正确答案或注入新模型。'),
('连续对话与业务推进','北京已订机票酒店→询价→留微信→交接；江南图文→英语→拒联→儿童→单人更正。','回复质量逐例复核为本轮代理审查，未经过业务人工验收。'),
('控制与故障','重复请求只建一个任务；生成中接管取消旧结果；人工期间客户消息保留；交回不重复人工已答问题；排队后Worker重启完成一次。','真实验证排队恢复；硬崩溃在途恢复主要由回归覆盖，并非本轮实际断电测试。'),
('定时与摘要','独立测试版本将顾问等待改为1分钟，真实到期执行一次并保留人工归属；40条前次回放触发真实Flash摘要。','没有改30分钟正式默认值。摘要输入只有客户原话，旧选项缺失保持原样，不变成已知需求。'),
('运营学习','页面标注“四钻→four-star”问题；首次截断失败，修复后生成产品范围内的表达案例；未修改事实，未通过的审批返回409。','候选仍因待审核项被挡在完整评测前。不能宣称学会、评测通过或已发布。'),
('30分钟运行观察','两会话＋后台摘要；实际调度、读取、比较、介绍工具与数据库。','模型为确定性模拟器，不计费；本地SQLite。不是Flash响应速度、PostgreSQL并发或测试服务器容量验收。')]
for row in rows:parts.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in row)+'</tr>')
parts.append('</table><h2>本轮修复</h2><section><ol><li>新增只读会话任务状态接口，刷新后恢复当前会话和任务订阅；断网后重连同一任务，不重发客户消息。</li><li>耗时栏改用当前运行记录的有效结果、工具结果和首字字段。</li><li>素材加载失败显示重载入口，联网恢复时重试失败图片。断网探针中17张失败图片全部重新加载。</li><li>学习 Agent 使用冻结发布版本的输出上限；当前候选为8192，而不是通用结构化生成默认2200。首次截断与费用保留，复测生成候选。</li></ol><p>未添加语义关键词拦截，未更换模型，未修改业务价格或默认资料。</p></section>')
parts.append('<h2>仍未通过的效果与资料问题</h2><table><tr><th>问题</th><th>现场证据</th><th>归属与后续</th></tr>')
issues=[('翻译改变事实','江南中文先明确“四钻，星级来源未知”，英文仍输出“4-star hotels”。','关键质量失败。工具已有正确评级字段；需要以完整多轮改进案例验证表达保真，不能改产品事实凑答案。'),
('酒店日期被推成可游玩时间','北京12/27–1/1正确计算5晚、6个日历日，随后却先说“比五天行程多约一天”“很可能有一天弹性”，航班时刻未定。','关键上下文推断缺口。晚数、日历跨度、完整可用天数应保持不同；程序计算正确不代表模型结论正确。'),
('过度解释内部资料','北京多轮反复强调“资料没有、系统没有、不是在等你的资料”，留资后仍长篇复述。江南已说日期未定，又重复追问月份。','接待方法与上下文使用。优先当前问题，简明说明未知，提供可做的下一步；不能将所有未知展开成清单。'),
('定时跟进价值不足','顾问说正在核实酒店，定时器到期后AI追加城市、档次、预算、房数等多个问题。','到期评估技术通过，但未证明值得触达。应按已有信息与顾问工作状态判断是否等待。'),
('介绍图片标题冲突','介绍胡雪岩故居／德寿宫的段落后，关联素材标题为“拙政园”，来源名ZJ3_拙政園.jpg。图能显示不等于匹配正确。','资料关系仍需复核；本轮不能凭建筑外观确定具体地点。该介绍包不得因此判为内容完全正确。'),
('学习闭环尚未完成','候选正确识别表达问题，但把“未知星级须保持未知”列为阻塞不确定项，当前停在review_required。','可人工复核后修订候选，再跑原案、变体、反例和保留集；本轮没有自动发布或伪造通过。')]
for row in issues:parts.append('<tr>'+''.join('<td>'+esc(v)+'</td>' for v in row)+'</tr>')
parts.append('</table><h2>实际对话</h2><p>绿色为本轮客户输入；下方是实际持久化AI／顾问回复。工具依据与全部状态保存在隔离数据库及JSON证据，不展示模型内部思考。</p>')
labels={c['session_id']:k for k,c in http['cases'].items()}
labels['a89644f9ba2e4aa5949e0bd159ad0d39']='页面：#1270 前两轮'
labels[background['timer']['session_id']]='定时跟进探针（1分钟测试政策）'
for sid,label in labels.items():
 parts.append('<details class="box"><summary>'+esc(label)+'</summary>')
 for r in records:
  if r['kind']=='message' and r['owner']==sid:
   p=r['payload'];parts.append('<p class="meta">'+('客户' if p['role']=='user' else '顾问演练' if p.get('actor')=='advisor' else 'AI实际回复')+' · '+esc(r['created_at'])+'</p><div class="'+('user' if p['role']=='user' else 'answer')+'">'+esc(p['content'])+'</div>')
 parts.append('</details>')
parts.append('<h2>浏览器证据</h2><div class="shots"><img src="desktop.png" alt="桌面真实图文介绍"><img src="mobile.png" alt="手机图文介绍"></div>')
parts.append(f'<h2>验证与费用</h2><section><p>最终回归：{esc(suite.attrib.get("tests"))}项，失败{esc(suite.attrib.get("failures"))}、错误{esc(suite.attrib.get("errors"))}。真实接待有效耗时样本{len(times)}轮，P50约{percentile(times,.5)}秒、P95约{percentile(times,.95)}秒；不含人工暂停的空回复，也不与模拟器混算。</p><p>本轮已核算费用约¥{budget["known_usage_cost_cny"]:.4f}，加保留的未确认请求预留，合计占用¥{budget["child_reserved_and_charged_cny"]:.4f}；授权余额约¥{budget["remaining_authorized_cny"]:.4f}。预先划入本轮的¥8已按实际占用回写主账本，其余归还；旧费用未重置。未确认用量没有按零元处理。</p></section>')
parts.append('<details class="box"><summary>30分钟观察原始汇总（模拟模型）</summary><pre>'+esc(json.dumps(summary['soak'],ensure_ascii=False,indent=2))+'</pre></details>')
parts.append('<details class="box"><summary>链路检查结果</summary><pre>'+esc(json.dumps({k:summary[k] for k in ['api_checks','image_recovery','gates_and_assets','restart']},ensure_ascii=False,indent=2))+'</pre></details>')
parts.append('<h2>交付状态</h2><section class="warn">本轮修改仅在独立本地测试环境验收，未推送或部署，未切换服务器默认版本。外部渠道发送／送达回执尚无接入层，本轮没有冒充渠道验收。回答质量存在关键失败，后续应先修正上述表达与上下文问题，再做有保留集的多轮复测；不宜以本次程序回归通过宣称已达到成熟业务接待。</section></main></html>')
(OUT/'全链路仿真验收报告.html').write_text(''.join(parts),'utf8')
print(OUT/'全链路仿真验收报告.html')
