"""Render a public engineering summary without copying private customer tapes."""
import json
import html
import xml.etree.ElementTree as ET
from pathlib import Path


def main():
    root = Path('docs/lifecycle-20261204')
    data = json.loads((root / 'batch.json').read_text(encoding='utf8'))
    review = json.loads((root / 'developer-review.json').read_text(encoding='utf8'))
    tests = ET.parse('output/lifecycle-20261204-tests.xml').getroot()[0].attrib
    esc = lambda value: html.escape(str(value))
    rows = []
    for r in data['rows']:
        auto = r.get('model_assessment') or {}
        timing = r['timing']['median_total_seconds']
        rows.append('<tr>' + ''.join('<td>' + esc(v) + '</td>' for v in (
            r['job'][:8], r['conversation'], r.get('model',{}).get('model',r['provider']) + '/' + r['thinking'],
            f"{r['recorded']}/{r['expected']}", r['answers'], r['awaiting_human'],
            auto.get('acceptable', '未评分'), r['review'],
            f'{timing:.1f}s' if timing is not None else '—')) + '</tr>')
    findings = ''.join('<h3>' + esc(r['job'][:8]) + ' · ' + esc(r['result']) + '</h3><ul>' +
                       ''.join('<li>' + esc(f) + '</li>' for f in r['findings']) + '</ul>'
                       for r in review['reviews'])
    body = f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>旅游接待 Beta · 生命周期优化记录</title>
<style>body{{font:16px/1.8 system-ui;color:#172536;background:#f5f7fb;margin:0}}main{{max-width:1180px;margin:auto;padding:32px}}article{{background:white;padding:24px;border-radius:12px;margin:16px 0}}h1,h2,h3{{line-height:1.4}}table{{border-collapse:collapse;width:100%;font-size:14px}}th,td{{padding:10px;border-bottom:1px solid #dfe4ea;text-align:left}}.scroll{{overflow:auto}}.status{{border-left:5px solid #b46900}}a{{color:#165eb6}}code{{overflow-wrap:anywhere}}</style>
<main><h1>旅游接待 Beta · 2026-12-04 优化记录</h1>
<article class="status"><h2>结论：候选开发与回放，尚未通过整体效果验收</h2>
<p>没有部署本轮候选，没有改动正式接待，没有向真实客户发送消息。程序测试通过不等于销售接待效果达标；自动评分与开发逐轮复核分开列出。</p></article>
<article><h2>本轮完成什么，为什么做</h2><ul>
<li>将31条来源价格记录的条件转为结构化规则，按人数计算拼团折扣及独团加价；保留原始资料和转换依据，未知条件保持待核实。避免明明有报价资料，却因旧格式不能计算而过早转人工。</li>
<li>提供星期、季节和已记录日期备选的明确上下文；记录与回复分别复核，不能把模型说“已记下”视为已经保存。</li>
<li>主接待说明区分实际查询与承诺查询，报价使用工具计算。没有加入选线关键词、固定邀联词句或生成后的删改。</li>
<li>将已选择的接待方法恢复为受信任的配置指令，避免与产品数据混为一层。业务可以按模式勾选基础方法，销售模式默认包含咨询与邀联；原平台模式不默认邀联。登录、保存、刷新与编译后的配置回读已在隔离浏览器验证，前端构建通过。</li>
<li>报价同时返回包含与不含项目，日期清单按连续区间无损压缩，原始调用记录保留。</li>
<li>报价工具接受未定日期区间，返回区间内适用报价与可计算日期，不把询问某个月变成客户已选择某一天。单住条款按所问旅行日期匹配，不因当前日期还没到旅行年份而遗漏。</li>
<li>工具成功保存需求或加载技能后，同一轮下一次模型调用立即取得已提交状态及生效方法，避免旧上下文继续影响后续选择。</li>
<li>两条桃花线路停用8段重复或不完整价格文案；费用包含与不含、单住补差单独提取。来源哈希、旧值、取舍理由保存；源文件变化必须重新核对，不能静默套用旧结论。</li>
<li>公共供氧文章中的具体赠送权益尚未确认逐产品范围，旧段落留在原始记录待核对；对客知识保留“供应与自备需求待确认”，具体线路已确认的设备配置继续使用。避免把公共文章直接当作全线赠送承诺。</li>
<li>完整介绍工具默认交付剩余整包，取消默认8项的隐含分页；模型仍可显式选择短段，已有进度继续去重。九条线路在隔离浏览器逐一验证，共216项、115张图片全部加载。这是工具与展示验收，不等于模型选择时机已通过。</li>
<li>补入拉萨市当地公开规定作为有地区范围的知识，仅说明该范围的规定，不据此创造供应商可提供的服务。后续回放仍出现未经核实的替代安排承诺，因此不能把“新增依据”写成“相关问题已经解决”。</li>
<li>缩小跨轮资料缓存，并优先保留已加载方法；被省略的查询保留重取入口。原始历史和工具记录完整保留。</li>
<li>使用同一客户原始长对话对照多个模型配置；所有变体均保存运行文件指纹。结果不足以证明更高推理档位一定更好。</li></ul>
<p>转换是获授权的开发测试取舍，不是供应商或业务批准。北京、云南及部分阿里价格条件尚未完整结构化，不能当作全线路报价均已验收。</p></article>
<article><h2>真实生命周期回放</h2><p>“记录到底”包含合法交接后的等待，不等于每轮都由 AI 回答，也不等于整段通过。历史客户原话按顺序重放，并非根据新回答实时生成的模拟客户；缺失图片及旧回复造成的上下文依赖单列。</p>
<p>冻结文本会话共{data['coverage']['eligible_text_conversations']}条；含以前批次累计实际开始{data['coverage']['unique_started']}条、记录至末轮{data['coverage']['unique_recorded_to_end']}条；还有{data['coverage']['not_recorded_to_end']}条未记录至末轮。全量真实会话并未测试完成，质量通过数不能用这些数字替代。</p>
<div class="scroll"><table><thead><tr><th>批次</th><th>源会话</th><th>模型/推理</th><th>记录轮数</th><th>AI答复</th><th>等待人工</th><th>模型认为可接受</th><th>开发复核</th><th>答复中位耗时</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div>
<p>耗时为该轮实测小样本，不能代替正式并发性能验收。</p></article>
<article><h2>逐轮复核发现</h2>{findings}</article>
<article><h2>测试与费用</h2><p>程序测试：{esc(tests['tests'])}项；失败{esc(tests['failures'])}、错误{esc(tests['errors'])}、跳过{esc(tests['skipped'])}。运行时间{esc(tests['timestamp'])}，对应本轮最后一次全量检查。</p>
<p>本次新增授权上限 ¥{data['authorization']['additional_cny']:.2f}；估算已计费 ¥{data['cost_estimate']:.4f}，未结算预留 ¥{data['unsettled_reservations']:.4f}；合计占用 ¥{data['total']:.4f}，剩余 ¥{data['remaining']:.4f}。旧账本费用和预留未清零；费用按配置费率估算，未替代供应商账单。</p>
<p>完整公开索引：<a href="batch.json">批次与费用</a> · <a href="price-coverage.json">价格转换覆盖</a> · <a href="developer-review.json">开发复核与未完成门槛</a> · <a href="introduction-ui-validation.json">全线路介绍展示</a>。原始对话与模型评分原文只保存在 private 目录，不发布到公网。</p></article>
<article><h2>尚未完成的目标</h2><ul>{''.join('<li>'+esc(x)+'</li>' for x in review['required_before_acceptance'])}</ul>
<p>只有全部必验门槛通过才发布到独立 Beta。当前资料导入、程序检查和局部效果改善，不应写成“产品已成熟”或“全量真实会话已通过”。</p></article></main></html>'''
    (root / 'report.html').write_text(body, encoding='utf8')
    print(root / 'report.html')


if __name__ == '__main__':
    main()
