"""Report recorded replies without exporting customer identities or reasoning."""
import html
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
P=ROOT/'private/advisor-quality-20261211'


def main():
    read=lambda p:json.loads(p.read_text('utf8'))
    rows=[];body=[]
    for stage,folder in [('四组初始对照',P),('增加原话重点',P/'focus-v2'),('只修正来源适用范围',P/'source-v3')]:
        for f in sorted(folder.glob('*/node*.json')):
            d=read(f);r=d.get('response',{})
            rows.append({'stage':stage,'arm':d['arm'],'case':d['case'],'turn':d['turn'],
                'status':d['status'],'characters':len(r.get('output','')),
                'code_and_data_manifest':str((folder/'manifest.json').relative_to(ROOT)),
                'output_path':str(f.relative_to(ROOT))})
            body.append('<section><h2>'+html.escape(f"{stage} · {d['arm']} · #{d['case']} 第{d['turn']}轮")+'</h2>'+
                '<p>客户原话：</p><pre>'+html.escape(d['input'])+'</pre><p>实际生成：</p><pre>'+
                html.escape(r.get('output',d.get('error','未完成')))+'</pre></section>')
    receipt=read(P/'settlement.json')
    review={'model':'deepseek-flash','scope':'Two real historical nodes, not 14 independent customers or full lifecycles',
        'runs':rows,'cost_cny':receipt['known_cost_cny'],'unsettled_requests':receipt['unresolved_request_count'],
        'gate':'not_passed','reviewer':'developer; not blinded, not business approval; no model judge',
        'findings':[
            {'case':1495,'result':'significantly_impairs_reception','evidence':'Baseline writes >=6 days into duration from a departure window. Candidates leave duration unknown but still treat April20 as a target ending or repeatedly ask an already expressed departure question. Final wording and persisted state must be evaluated separately.'},
            {'case':870,'result':'mixed_useful_but_not_stable','evidence':'Some candidate outputs retrieve document-specific health conditions. Others omit them or lead with internal data limitations. Not all verbosity is a critical failure; missing prices are a separate configuration limitation.'}],
        'coverage':{'planned_nodes':8,'completed_unique_nodes':2,'initial_arms':4,
            'initial_runs':8,'focus_retests':4,'source_retests':2,'lifecycle_runs':0,
            'held_out_executed':0,'critical_repeated_three_times':False},
        'source_correction':'Six AU Chinese records explicitly inherit Taiwan 1.0 in HTML section4-s3; source-market label is not a documented Taiwan exclusion. Corrected only candidate metadata; legacy fares and introduction packages not restored.',
        'tests':{'pre_focus_full_passed':1082,'focus_full_passed':1084,
            'final_targeted_passed':36,'note':'Final targeted checks include source-review and fresh-read priority added after full-suite collection. Paid outputs precede the final priority-order change; no claim of final-version model acceptance.'},
        'not_completed':['remaining six node comparisons','six continuous dialogues','held-out acceptance and critical repeats','40-scenario final acceptance','UI and soak acceptance','default Beta release'],
        'next_dependency':'User decision on completing six explicitly inherited Taiwan base products in isolated Beta candidate; request sent, not treated as approved.',
        'production_modified':False,'default_beta_changed':False}
    (ROOT/'docs/advisor-quality-results-20261211.json').write_text(json.dumps(review,ensure_ascii=False,indent=2),'utf8')
    head='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><style>body{max-width:1000px;margin:35px auto;padding:0 20px;font:16px/1.75 system-ui;color:#213047}section{padding:20px;border:1px solid #ccd8e7;margin:20px 0;border-radius:10px}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccd8e7;padding:9px;text-align:left}</style>'
    (P/'casebook.html').write_text(head+'<title>顾问候选真实回复对照</title><h1>14次真实节点运行原文</h1><p>只含两个真实节点，不是14位客户或完整生命周期。开发复核尚未通过；未发送给客户。</p>'+''.join(body)+'</html>','utf8')
    report='''<title>顾问能力改造阶段报告</title><h1>顾问能力改造与对照结果 · 2026-12-11</h1>
<p><strong>代码候选与源码核查已完成，效果门槛未通过，未发布。</strong>本轮未修改1.0、未切换默认Beta、未发送真实消息。</p>
<section><h2>为什么做／实际改动</h2><p>在原主模型循环中增加只读业务上下文，按当前查询与已记录产品准备事实及条件；把最新客户原话单独放在资料之后。修订现有身份、咨询、介绍、比较、邀联与沉默承接方法，保留模型自主选择。没有新增语义分类模型、关键词拦截或生成后改句。</p><p>预加载沿用原权限和公开资料过滤；产品关系区分已选、讨论、推荐和本轮查询；超过容量时整体省略并提供回读，不截断事实条件。最新查询优先于旧讨论对象。</p></section>
<section><h2>真实测试结果</h2><p>先在两个高风险真实节点完成A/B/C/D四组8次运行，发现问题后增加原话重点复测4次，再只改资料范围复测2次。共14次，不是14个独立场景。未继续跑剩余6个节点、连续生命周期或保留集，避免重复扩大尚未达标的候选。</p>
<table><tr><th>案例</th><th>发现</th><th>实际效果</th></tr><tr><td>#1495 出发日期</td><td>旧对话已错误解释为6天假期；2.0基线又把此推断写入需求。</td><td>候选没有再写入6天时长，但最终回复仍反复追问或按4月20日结束来建议。说明状态正确不等于回答正确，未通过。</td></tr><tr><td>#870 费用、餐食、70岁朋友</td><td>报价缺失与服务条件检索混在一起。</td><td>部分候选能查到证件对应的健康证明条件；回复仍偏长、反复解释缺价。不能把全部问题归为模型，也不能把语气润色当硬失败。</td></tr></table>
<p>所有对照固定Flash低推理档位。最初四组使用同一资料，来源修正另作单因素实验。开发评审不是盲评，也不是业务认可；没有使用模型评分，没有宣称转化提升。</p></section>
<section><h2>发现了明确的数据继承问题</h2><p>原HTML 4-s3标题是“跟台湾1.0一样的（不重给）”，明确将酒店、车辆、每日行程、包含项、报价等指向台湾基础资料。此前候选却标成其他市场承接未确认。这不是客户地域决定的新限制。</p><p>已在隔离候选纠正六条产品的来源说明，没有恢复旧价格或介绍包。缺少的基础依赖已对应到实际1.0运行快照：</p>
<table><tr><th>新版产品</th><th>对应基础产品</th></tr><tr><td>au-cn-a10</td><td>tibet_overview_10d（全览10日）</td></tr><tr><td>au-cn-b8</td><td>tibet_essence_8d（精华8日）</td></tr><tr><td>au-cn-l8</td><td>tibet_linzhi_8d（林芝8日）</td></tr><tr><td>au-cn-p11</td><td>peach_11d_2027（桃花11日）</td></tr><tr><td>au-cn-p9</td><td>peach_9d_2027（桃花9日）</td></tr><tr><td>au-cn-w8</td><td>tibet_winter_8d（冬游8日）</td></tr></table>
<p>已发起明确取舍请求：是否允许仅补齐这六条被新HTML引用的基础资料到独立Beta候选。此前清空要求与计划中的恢复审核要求仍有效；未收到回答前不视为批准。不会恢复旧提示词、旧待发任务或改动正式接待。</p></section>
<section><h2>程序验证与费用</h2><p>第一版全量1082项通过；加入原话重点后的全量1084项通过。最终新增来源核验及查询优先级后，36项针对性测试通过。最后一项查询排序修订晚于付费样本冻结，未宣称最终代码已通过模型验收。</p><p>本轮费用：CNY_COST元；未结算请求0，未用预留已退回累计账本。与前批合计约17.15元，未动用扩大批次。完整账本和输入输出保留私有目录。</p></section>
<section><h2>后续与未完成</h2><p>先解决明确的资料继承取舍，再建立完整业务资料与当前缺项资料的隔离对照。同时继续针对“正确需求状态却输出错误建议”定位，不能以补价代替日期问题修复。质量门槛通过后才执行连续回放、保留集、跨语言/拒联/沉默检查、界面与30分钟并发观察，最后发布Beta。</p><p>本轮说明了改造的实际边界：方法和上下文结构已经可改可测，但没有证明接待效果稳定改善。剩余工作与失败证据保留，不把阶段候选称为成熟交付。</p></section>'''
    report=report.replace('CNY_COST',f"{receipt['known_cost_cny']:.8f}")
    (ROOT/'docs/advisor-quality-results-20261211.html').write_text(head+report+'</html>','utf8')
    print(json.dumps({'runs':len(rows),'cost_cny':receipt['known_cost_cny'],'gate':'not_passed'}))


if __name__=='__main__':main()
