"""Public, bounded evidence report. Never exports private provider requests."""
import hashlib
import html
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
BATCH = ROOT / 'private/advisor-repair-20261212'


def read(path):
    return json.loads(path.read_text('utf8'))


def main():
    review = read(BATCH / 'review.json')
    source = ROOT / 'private/clean-dependencies-20261212-v5'
    audit = read(ROOT / 'private/clean-dependencies-20261212-v3/review.json')
    price_audit = read(source / 'price-review.json')
    graph = read(source / 'catalog.json')
    runs = []
    for folder in sorted(BATCH.iterdir()):
        if not folder.is_dir() or not (folder / 'manifest.json').exists():
            continue
        manifest = read(folder / 'manifest.json')
        for path in sorted(folder.glob('*-B-*.json')):
            run = read(path)
            turns = run.get('dialogue', [])
            key = folder.name + '/' + path.stem
            verdict = review['runs'].get(key, {'verdict': '待复核', 'reason': ''})
            runs.append({'candidate': folder.name, 'case': run['case']['source_conversation_id'],
                'turns': sum('input' in t for t in turns),
                'background_evaluations': sum('background_task' in t for t in turns),
                'complete_tape': run.get('customer_tape_complete', False),
                'digest': manifest['digest'], 'journey_frame_trial': manifest.get('journey_frame_trial', False),
                'file_sha256': hashlib.sha256(path.read_bytes()).hexdigest(), **verdict})
    regression = (ROOT / 'output/repair-final-regression-20261212.txt').read_text('utf8')
    passed = re.search(r'(\d+) passed', regression)
    if not passed:
        raise ValueError('Final regression not completed')
    result = {'date': '2026-12-12', 'status': 'candidate_only_not_deployed',
        'source_review': {'source_facts': len(audit['facts']),
            'selected_source_facts': sum(bool(f['restored_quotes']) for f in audit['facts']),
            'new_scoped_facts': sum('-clean-' in f['id'] for e in graph['entities'] for f in e['facts']),
            'new_introductions': sum(p['version'] == 'reviewed-dependencies-20261212' for p in graph['introductions']),
            'source_sha256': audit['source_sha256'], 'catalog_sha256': hashlib.sha256((source/'catalog.json').read_bytes()).hexdigest(),
            'scope': 'Development rehearsal approval, not production business approval',
            'restored_prices': sum(len(p['offer_ids']) for p in price_audit),
            'restored_room_terms': len(price_audit),
            'unrestored': ['Other 134 old tariff candidates','60 old image assets','old blanket document/health rules','unverified oxygen and gift promises','Beijing conflicting old baseline']},
        'runtime_change': 'Automatic operation-selected methods apply within the current turn. Explicit skill loads, historical source evidence and actual execution receipts remain available.',
        'regression_passed': int(passed[1]), 'runs': runs, 'review': review,
        'settlement': read(BATCH/'settlement.json') if (BATCH/'settlement.json').exists() else None}
    dest = ROOT/'docs/advisor-repair-20261212.json'
    dest.write_text(json.dumps(result, ensure_ascii=False, indent=2), 'utf8')
    esc = html.escape
    rows = ''.join('<tr>' + ''.join('<td>'+esc(str(v))+'</td>' for v in
        (r['candidate'], '#'+str(r['case']), r['turns'], r['background_evaluations'], r['verdict'], r['reason']))+'</tr>' for r in runs)
    excerpts = ''.join('<article><h3>'+esc(e['title'])+'</h3><p>客户：'+esc(e['customer'])+
        '</p><blockquote>'+esc(e['answer'])+'</blockquote><p>'+esc(e['assessment'])+'</p></article>' for e in review['excerpts'])
    s = result['source_review']
    settlement = result['settlement']
    budget_text = ('本批实耗及保留费用 ¥%.4f，未使用 ¥%.4f；未结算请求 %s。' %
        (settlement['cost_and_reservations_cny'], settlement['unused_calibration_cny'], settlement['unresolved_request_count'])) if settlement else '尚未结算；不得将预留额当作实际费用。'
    doc = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>第二批修复与干净资料恢复 · 2026-12-12</title><style>body{max-width:1100px;margin:36px auto;padding:0 24px;font:16px/1.8 system-ui;color:#243348}h1,h2,h3{line-height:1.4}table{border-collapse:collapse;width:100%;font-size:14px}td,th{border:1px solid #ccd6df;padding:10px;text-align:left;vertical-align:top}aside,blockquote{background:#fff3dc;padding:16px;margin:18px 0}article{border-bottom:1px solid #ddd;padding:12px 0}a{color:#215bb5}</style>
<h1>第二批修复与干净资料恢复</h1><p>2026-12-12 · 独立本地演练 · DeepSeek Flash · 未向真实客户发送</p>
<aside>资料恢复与程序修复已形成候选；真实对话效果未通过发布门槛。没有切换默认Beta，没有修改1.0生产。</aside>
<h2>本批授权与目标</h2><p>从12月11日已授权200元中划拨最多10元，不新增总额度。目标是补齐新版明确继承但缺失的基础业务依据，修正方法加载，并用真实连续对话验证；不是扩大到剩余全量会话。</p>
<h2>资料：恢复什么，为什么</h2><p>新版中文资料明确继承台湾基础线路。逐项审查''' + str(s['source_facts']) + '条旧事实，选择' + str(s['selected_source_facts']) + '条的适用片段，形成' + str(s['new_scoped_facts']) + '''条带来源和产品范围的事实，以及六套简明介绍包。每套包含新版地图、线路安排、团型、包含、不含、休息安排及购物约定。不是恢复旧版全部长介绍。</p>
<p>保留来源文件哈希、原始位置和取舍记录；当前海报逐张校验文件哈希与可用状态。介绍正文使用可读文字，结构化内部字段不直接展示给客户。</p>
<p>进一步核对后，选择恢复桃花11日与9日的16条2027年价格档位、两条全程单住房差及两条报价范围说明。来源基础价分别为12,780元、10,780元；按旧系统实际启用且有业务来源的累计人数优惠计算，每个报价档位只扣一次。四人独团分别为12,980元、10,980元/人；五人独团无对应档位，保持待核价。日期限2027年3月20日至4月10日，中文导游产品，儿童价格未知。</p>
<p>价格恢复前把人数、团型、日期、星期和折扣转换为明确字段，报价说明及单住房差单独保存。23项报价专项通过，包括过期/范围外日期、错误团型、儿童未知、英文产品不串价。未恢复其余134条旧价格候选、60张旧图片、旧健康或办理期限的笼统政策，以及未核实的供氧、赠送和北京旧版冲突内容。现有新版价格与条款没有被覆盖；旧12180促销价和旧模板不回灌。</p>
<h2>程序与方法：做了什么</h2><p>自动技能加载原来会把历史介绍、规划、报价动作一直带到后续轮次。现限定为当前轮实际操作；模型主动load_skill选择仍可复用。没有新增客户关键词判断，没有增加串行审批模型或改写最终答案。</p>
<p>试验了“当轮任务优先、客户需求与顾问建议分开”的方法，以及把客户时间与产品起终点并列的输入试验。它们没有稳定消除日期误读；输入试验仅存在于测试脚本，没有接入正式运行逻辑。方法候选未设为默认。</p>
<h2>验证结果</h2><p>最新运行代码全量回归''' + str(result['regression_passed']) + '''项通过（2项警告）。程序通过不等于业务效果通过；下列评价来自逐例开发复核，未调用评分模型，也不冒充业务人工验收。</p>
<table><thead><tr><th>候选</th><th>真实会话</th><th>客户回合</th><th>后台评估</th><th>结论</th><th>依据</th></tr></thead><tbody>''' + rows + '''</tbody></table>
<p>同一案例的不同候选不能算成多个独立场景。部分长会话只运行到指定边界；历史客户原话接到新生成回复后，指代和分支可能变化，不能伪称真实客户接受了新建议。人工接管后的取消属于正确的权限行为。</p>
<h2>保留的实际回复证据</h2>''' + excerpts + '''<h2>为什么还未通过</h2><p>客户需求的结构化记录可以是正确的，但模型最终仍会用产品天数重新解释客户出发日期，或把未知衔接说成回程安排。这一批证明补资料和调整方法加载不足以稳定解决该类错误。不能继续把每次失败都归因于业务没提供资料，也不能靠追加同一句禁止话术宣称修好了。</p>
<h2>下一步与边界</h2><p>保留已核实的资料和程序修复；失败的表达与输入候选不发布。下一轮应先冻结这些真实错误节点，把已记录客户事件、模型提出的假设和算式含义逐项对照，验证能否通过更直接的业务输入改善，而不是重复运行同一失败版本。若主模型仍不能稳定保持含义，应明确报告能力边界和可选取舍，不自行增加第二模型审批或关键词拦截。</p>
<p>未完成：日期更正质量门槛、全部生命周期扩展、业务人工验收及测试服务器发布。本批也未重新执行全站浏览器或30分钟负载验收。''' + esc(budget_text) + '''</p>
<p><a href="advisor-repair-20261212.json">结构化结果与证据哈希</a></p></html>'''
    (ROOT/'docs/advisor-repair-20261212.html').write_text(doc, 'utf8')
    print(json.dumps({'runs': len(runs), 'regression_passed': result['regression_passed'], 'source_review': s}, ensure_ascii=False))


if __name__ == '__main__':
    main()
