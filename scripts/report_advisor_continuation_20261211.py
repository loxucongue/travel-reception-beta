"""Publish bounded evidence, explicitly separating invalid trials and lifecycles."""
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/advisor-history-20261211'


def read(path):return json.loads(path.read_text(encoding='utf8'))


def main():
    audit=read(OUT/'input-integrity-audit.json')
    receipt=read(OUT/'settlement.json')
    inherited=read(ROOT/'private/inherited-products-review-20261211/source-review.json')
    lives=[]
    reviews={
        1501:('可用但可润色','记住两位、2027年10月底、北京6天＋西安3天；考虑后未再次邀联。表达偏长，未据此否决。'),
        1781:('明显影响接待','考虑与等待阶段没有重复邀联；但横店衔接缺交通依据时，仍提出一两天绕行并称较不绕路，超出已验证资料。'),
        1495:('明显影响接待','连续演练没有旧助手错误文本，仍过度追问假期长度；把缺报价表说成产品本来需要人工核价，相邻轮次重复邀联。')}
    for path in sorted((OUT/'lifecycles').glob('*-B-1.json')):
        data=read(path);cid=data['case']['source_conversation_id'];turns=[t for t in data['dialogue'] if 'input' in t]
        verdict,reason=reviews[cid]
        lives.append({'case':cid,'customer_turns':len(turns),'complete_customer_tape':data.get('customer_tape_complete',False),
            'failure':data.get('failure'),'developer_review':verdict,'reason':reason,
            'dialogue':[{'input':t['input'],'output':t['output'],'job_status':t['job_status']} for t in turns],
            'evidence':str(path.relative_to(ROOT))})
    known=receipt['known_cost_cny']+read(ROOT/'private/advisor-quality-20261211/settlement.json')['known_cost_cny']+read(ROOT/'private/lifecycle-20261211/calibration/settlement.json')['known_cost_cny']
    result={'status':'development_continues_quality_gate_not_passed','deployed':False,
        'runtime_changes_this_batch':False,'model':'deepseek-flash','reasoning':'low',
        'integrity':{'audited_node_runs':audit['total'],'wrong_order':audit['order_mismatches'],
            'old_controlled_comparisons':'unreliable_when_input_order_differed',
            'fixed_nodes':sum(r['new_prepaid_gate'] for r in audit['runs'])},
        'tests':{'full_suite':1095,'warnings':2,'post_suite_targeted':25,
            'note':'Full suite plus 25 relevant targeted checks after prepayment integrity and grouped-turn checks were added; counts are not unique-scenario quality evidence.'},
        'offline_dependencies':{'products':len(inherited['products']),
            'source_excerpts':sum(len(p['facts']) for p in inherited['products']),
            'ordered_groups':sum(len(p['ordered_introduction']) for p in inherited['products']),
            'price_scripts':sum(len(p['price_scripts']) for p in inherited['products']),
            'activated':False,'permission':'Specific legacy-dependency restoration question remains pending'},
        'cost':{'batch_known_cny':receipt['known_cost_cny'],'unresolved':receipt['unresolved_request_count'],
            'dec11_known_cny':known,'first_calibration_remaining_cny':50-known,
            'extra_150_allocated':False},
        'lifecycles':lives,'review_scope':'Developer review, not business acceptance; historical customer tape is not a real reaction to Beta. Attachments not fully reproduced. No English acceptance in this batch.',
        'next':['Resolve source inheritance, then replace missing-base notes with sourced product facts and applicable price rules',
            'Record actual contact invitations independently of customer contact consent; main Agent still chooses when',
            'Retest corrections and unsupported trip conclusions on source-faithful nodes and held-out lifecycles',
            'Complete original 40-case, bilingual, risk-repeat, browser and 30-minute operation gates before Beta switch']}
    (ROOT/'docs/advisor-continuation-20261211.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    sections=[]
    for life in lives:
        details=''.join('<details><summary>第'+str(i+1)+'轮：'+html.escape(t['input'])+'</summary><pre>'+html.escape(t['output'])+'</pre></details>' for i,t in enumerate(life['dialogue']))
        sections.append(f"<section><h2>#{life['case']} · {life['developer_review']}</h2><p>{life['reason']}</p>{details}</section>")
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>顾问质量改造·续阶段证据</title>
<style>body{font:16px/1.7 system-ui,sans-serif;max-width:1000px;margin:40px auto;padding:0 24px;color:#243145;background:#f5f7fa}section{background:white;padding:24px;margin:18px 0;border-radius:12px}pre{white-space:pre-wrap;font:inherit}summary{cursor:pointer;padding:10px}table{width:100%;border-collapse:collapse}td,th{padding:10px;border-bottom:1px solid #ddd;text-align:left}.alert{border-left:5px solid #c75b36}</style>
<h1>顾问质量改造：输入修复、连续演练与资料依赖</h1><p>2026-12-11 · 开发继续中 · 未切换默认Beta · 未发送真实客户消息</p>
<section class="alert"><h2>先纠正测试证据</h2><p>审计25次已保存节点请求，其中20次与原历史前缀顺序不一致。原因是批量写入时间相同后按随机ID排序；旧回放还把部分系统活动当成顾问发言。原结果保留，但存在这些问题的试验不能作为受控方法优劣的可靠结论。</p><p>现已按来源时间与事件编号组装对话、排除非对话系统事件，并在数据库读取和实际模型请求两处检查顺序；不符时在费用预留及HTTP请求前停止。既有共用节点脚本也已修正。不是对客户文本做关键词过滤。</p></section>
<section><h2>本阶段完成什么，为什么</h2><table><tr><th>工作</th><th>结果</th><th>意义与边界</th></tr>
<tr><td>旧历史格式、连续承接技能对照</td><td>未证明稳定改善，均未发布</td><td>不将一次看似变好当成采用依据；旧顺序问题使比较需重做</td></tr>
<tr><td>修正后的真实节点</td><td>日期误解仍存在；拒绝联系能保存停止主动联系状态</td><td>测试脚本不是全部根因，回复与状态均须验收</td></tr>
<tr><td>连续客户生命周期</td><td>见下方完整对话与开发逐例复核</td><td>只输入真实客户原话，使用新助手回复和持久状态；不宣称真实转化提升</td></tr>
<tr><td>六条继承线路整理</td><td>112段来源、60个介绍段落、51份报价文案</td><td>仅离线待审资料；没有启用旧价格，也没有恢复旧提示词</td></tr>
<tr><td>免费回归</td><td>全量1095项通过，新增门槛后25项相关复测通过</td><td>两项依赖弃用警告；程序通过不等于效果通过</td></tr></table></section>'''
    page+=''.join(sections)
    page+=f'''<section><h2>费用与发布</h2><p>本批已结算 ¥{receipt['known_cost_cny']:.4f}，未结算请求 {receipt['unresolved_request_count']}。12月11日首批校准累计 ¥{known:.4f}，距首批50元上限还余 ¥{50-known:.4f}；其余150元未扩大分配。</p><p>当前仍有关键效果缺口，未部署、未切换默认资料。六条基础资料的恢复确认仍待回复；明确的继承原文与转换草稿已经准备好。</p></section>
<section><h2>下一阶段</h2><ol><li>补齐新HTML明确引用的基础资料，并将开发导入缺口与真实业务限制分开。</li><li>完善实际邀联记录，使“已邀联”与“客户已同意／已留资”分别可追溯；语义选择仍由主模型完成。</li><li>用修复后的回放门槛验证日期更正、未知条件和相邻轮次邀联，再覆盖保留集。</li><li>完成原定中英文40场景、关键风险重复、浏览器及30分钟运行观察；未过质量门槛不发布。</li></ol><p>此报告是开发复核，尚无业务盲审。内容过长单列润色；事实错用、无依据确定安排及明确拒联后打扰仍阻止通过。</p></section></html>'''
    (ROOT/'docs/advisor-continuation-20261211.html').write_text(page,encoding='utf8')
    print(json.dumps({'lifecycles':len(lives),'customer_turns':sum(l['customer_turns'] for l in lives),'cost_cny':receipt['known_cost_cny'],'quality_gate':'not_passed'}))


if __name__=='__main__':main()
