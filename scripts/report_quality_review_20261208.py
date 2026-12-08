"""Reproducible human-readable review report; no paid calls or live mutations."""
from pathlib import Path
from html import escape
import json

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/quality-review-20261208'
g=json.loads((OUT/'catalog.json').read_text('utf8'))
rows=''.join('<tr><td>'+escape(e['id'])+'</td><td>'+escape(next(iter(e['names'].values())))+'</td><td>'+str(len(e['module_ids']))+'</td><td>'+str(len(e['material_ids']))+'</td></tr>' for e in g['entities'] if e['kind']=='route')
runs=[]
for name in ['quality-run-1','quality-run-2','quality-final-server','quality-reasoned-holiday','quality-discovery-holiday','quality-discovery-final']:
    r=json.loads((OUT/(name+'.json')).read_text('utf8'))
    runs.append((name,sum(len(d['turns']) for d in r['dialogues']),r['after_reserved_cny']-r['before_reserved_cny']))
tests=''.join(f'<tr><td>{name}</td><td>{turns}</td><td>¥{cost:.4f}</td><td>未通过或未完成</td></tr>' for name,turns,cost in runs)
html='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>资料委托审核与回答质量复核 · 2026-12-08</title>
<style>body{max-width:1050px;margin:36px auto;padding:0 22px;font:16px/1.75 system-ui;color:#183047;background:#f7f9fc}h1,h2{line-height:1.35}section{background:white;padding:24px;margin:22px 0;border:1px solid #dce4ed;border-radius:12px}table{border-collapse:collapse;width:100%;font-size:14px}td,th{padding:9px;border:1px solid #dce4ed;text-align:left}th{background:#eef4fa}.warn{padding:16px;border-left:5px solid #b96b16;background:#fff7e7}code{overflow-wrap:anywhere}small{color:#526678}a{color:#075aa8}</style>
<h1>资料委托审核与回答质量复核</h1><p>2026年12月8日 · 独立 Beta · 代码候选 <code>4631e118</code></p>
<div class="warn"><b>资料审核完成，回答质量尚未验收通过。</b>本轮没有切换测试服务器的默认版本，也没有修改1.0或Rujing2、发送真实客户消息。候选已安装本地；线上仍为 <code>e6184c3a</code>。</div>
<section><h2>本轮为什么这样做</h2><p>按用户委托，开发直接审核资料和图片，不把大量匹配工作退回业务。优化以最终回复质量为先：资料能被发现、适用范围不串用、回答有依据、邀联自然。没有增加关键词语义拦截、强制选线或生成后删句。</p>
<p>资料只取12月6日四份HTML及配套图片；没有借用旧1.0内容填补缺项。审核结论供Beta演练，原文及差异可追溯，不代表当前报价、库存、法规或健康承诺已经获得生产业务确认。</p></section>
<section><h2>资料与图片审核结果</h2><table><tr><th>范围</th><th>处理结果</th></tr>
<tr><td>395条业务对象</td><td>358条启用、37条停用留档；包括原89条待审核内容，当前无待审核对象。</td></tr>
<tr><td>505条图片记录</td><td>全部视觉检查，选择223张清晰原图启用；282条重复图或冲突图停用留档。原345条待审核记录全部处理。</td></tr>
<tr><td>关联与来源</td><td>启用素材无未关联项；所有原文件哈希、双方引用、介绍包引用校验通过。停用图不被当成待匹配。</td></tr>
<tr><td>新结构</td><td>3个目的地、20条线路、125个模块、94个体验、116条共享知识。另保留3个参考价格方案、2项费用条款和江南30项有序介绍。</td></tr>
<tr><td>后台留痕</td><td>906个对象审核记录，15个既有问题已形成处理决定；原目录、历史版本、账号与费用账本保留。</td></tr></table>
<p>重点取舍：A10英文海报D4/D5与简体图冲突，英文图停用；其余5张英文地图只绑定对应澳洲中文产品，避免误当英文私人团。上海1933、成都文殊院等图片按原文及图像重新关联。缺少准确配图的内容保留无图，不用相似景点冒充。</p>
<p>28条问答整理为有来源的答复依据，18项延伸建议改为可发现的体验；21条方法重复内容停用，16条中英文重复组合关联已有模块。缺少独立售价的参考组合改为“未确认”，不再当作“禁止出售”。</p></section>
<section><h2>回答逻辑与资料使用改动</h2><ol><li>检索结果直接提供已有服务配置、参考出发条件和产品适用范围，模型无需猜测同名产品是否相同。</li><li>知识目录由前12条带长摘要改为最多128条简明标题，并明确是否完整；本批116条均可发现，答案仍需调用工具读取依据。</li><li>把景观卡、英文私人团待确认方案、澳洲中文完整海报分开；假期表与按州推荐的营销判断分开。</li><li>修订原有咨询与邀联技能，精简模式目标；没有为每个失败句追加程序分支。</li><li>启用已有受总时长与预算约束的工具耗尽收尾能力。完成范围标记为有限，不冒充整项任务已完成。</li></ol>
<p>实际改善：成都延伸资料和照片已能发现；新州假期表可以查到并计算19个日历天；拒绝换平台及语言切换能够承接。检索改善不等于最终答案已可靠。</p></section>
<section><h2>真实回复复核：未通过</h2><p>共35轮完成回复，另有工具轮数耗尽及预算停止的未完成轮。均为DeepSeek Flash；另对同模型低推理档做小范围对照，未切换其他付费模型。代码执行完成与质量通过分别统计。</p>
<table><tr><th>记录</th><th>完成轮数</th><th>费用及预留增量</th><th>质量结论</th></tr>'''+tests+'''</table>
<p><b>关键失败：</b>澳洲假期场景曾把月份说错，目录修正后仍把营销判断说成确定花况、擅自推断请假天数；北京场景有未取证的无障碍通行建议、重复邀联，且回答大量解释内部资料缺项。低推理档没有稳定解决这些问题。</p>
<p>最新候选完成北京3轮，第4轮因预留额度不足停止；最新假期修订未完成最终复测。没有覆盖全产品、40个独立场景及完整生命周期验收，因此不报告90%通过率。</p>
<p>本轮累计费用及预留增量约 ¥4.54。本地约 ¥2.01，服务器从已授权、已在本地预留的分配中使用约 ¥2.53，不重复登记授权。剩余本地约 ¥0.36、服务器约 ¥0.24，不能跨批借用；已询问追加最多10元，未获确认不新增额度。</p></section>
<section><h2>工程与界面验证</h2><p>最终全量：<b>982项通过</b>（347秒，2条警告）；专项33项通过。TypeScript/Vite构建通过。Playwright验证登录、候选选择、待确认与未关联均为0、前后变更与来源显示；素材首屏20张滚动加载后全部成功。停用状态现在在变更详情中可见，避免与“审核已完成”混淆。</p>
<p>原本地数据库已备份，再事务导入新候选，安装过程保护原账号和账本。未执行公网版本切换，故本报告不声称完成公网发布验收或30分钟负载观察。</p></section>
<section><h2>当前线路目录</h2><p>“已审核”表示依据及测试取舍已整理，不表示每条线路都有完整报价、完整介绍包或效果已验收。模块数为当前逐日记录，0不代表业务不提供行程。</p><table><tr><th>ID</th><th>线路</th><th>模块数</th><th>关联图片数</th></tr>'''+rows+'''</table></section>
<section><h2>后续只围绕回答质量推进</h2><ol><li>以已有失败完整对话为回归依据，集中修正无依据推断、邀联节奏和表达冗长，不再用资料数量代替效果。</li><li>保留相同Flash、相同资料的前后对照；先通过关键风险，再扩展多轮与未参与调试的保留场景。</li><li>预算确认前完成免费回归和资料可用性检查；达到质量门槛后，按既有发布规范切换独立Beta入口。</li></ol>
<p>用户无需重新审核这批图片。以后发现偏差，可在对应产品、素材或共享知识中修改，审核记录保留本轮原文和取舍。</p>
<p>详细证据在 <code>private/quality-review-20261208/</code>：review-ledger.json、material-evidence.json、manual-quality-assessment.json、quality-*.json、local-discovery-install.json、browser-checks.json。原文件与测试对话未公开到报告。</p></section></html>'''
path=ROOT/'docs/quality-review-20261208.html'
path.write_text(html,'utf8')
print(path)
