"""Report source repairs separately from method changes and whole-product acceptance."""
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]


def build():
    groups=[]
    for folder,title in [('advisor-mandarin-options-trial-20261211','中文导游包团选项'),
                         ('advisor-tip-terms-trial-20261211','小费条款的产品归属')]:
        base=ROOT/'private'/folder
        cases=[]
        for path in sorted(base.glob('*-B-*.json')):
            raw=json.loads(path.read_text('utf8'))
            turns=[{'turn':t.get('source_turn'),'customer':t.get('input','（定时评估，无客户新消息）'),'reply':t['output'],
                    'job_status':t['job_status'],'action':t.get('terminal_action'),
                    'tool_names':[e['name'] for e in t.get('tool_evidence',[])]}
                   for t in raw['dialogue']]
            cases.append({'label':raw['label'],'synthetic':bool(raw['case'].get('synthetic')),
                          'complete':raw['customer_tape_complete'],'turns':turns})
        groups.append({'title':title,'folder':folder,'cases':cases,
                       'settlement':json.loads((base/'settlement.json').read_text('utf8')),
                       'source_review':json.loads((base/'source-review.json').read_text('utf8'))})
    result={'status':'isolated_data_candidates_not_released','groups':groups,
            'scope':'Both changes use the supplied Dec6 HTML only. No inherited 1.0 source was activated. Product binding is reviewed data; customer intent and response remain model decisions.',
            'review':'Development review, not independent business approval. Repeated tapes do not add independent scenarios.',
            'unchanged':'Runtime, Flash model, contact methods, fares, permissions and default deployed release.',
            'findings':{
                'mandarin_options':'Real #1813 can explain the documented four-or-more Mandarin private option and hand off after contact. Synthetic three→four case retains unknown arrangements for three, then identifies the option for four without confirming inventory or fare. One real tape and one synthetic case only.',
                'tip_terms':'Three independent runs of #1535 state Chinese shared-tour tip terms are unknown; none treats the private-tour fee as its confirmed charge. The English synthetic E10 case retains CNY30/person/day for each guide and driver, voluntary and not included. Narrow applicability objective observed, not full lifecycle acceptance.',
                'polish_and_risk':'First tip replay adds broad industry commentary; third unnecessarily expands a private-tour total and reasks a service choice. Replies remain long. These are recorded separately from the original unconditional fee-policy error; an independent business reviewer has not approved them.',
                'combined':'Contact method plus both data repairs compile together, but the combined candidate has not been run through complete model acceptance or deployed.'},
            'remaining':['Date/transport reasoning errors','Other private-service facts in proactive replies need scope review','Full product and language lifecycle acceptance','30-minute stability and deployment gates']}
    path=ROOT/'docs/advisor-data-repairs-20261211'
    path.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    esc=html.escape
    page='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>业务资料关联与费用条款修正</title><style>body{max-width:1000px;margin:36px auto;padding:0 20px;font:17px/1.7 system-ui}section{background:#f4f7fb;padding:22px;border-radius:12px;margin:20px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}summary{cursor:pointer}</style><h1>业务资料关联与费用条款修正</h1><section><p>这次处理两项具体资料缺口：业务原文已允许四位以上选择中文导游包团，但线路对象没有关联；英文私人团的小费条件放在通用问答中，导致中文拼团回答串用。分别用现有共享事实与产品费用条款结构修正，未增加关键词拦截或专用Agent。</p><p>仅使用12月6日提供的新HTML；没有恢复此前要求清空的旧报价或旧权益。两个数据候选分开测试，模型、运行框架和接待方法不变。以下保留完整回复，是否达到业务效果应看整段及适用依据，而非固定措辞。</p></section>'''
    for group in groups:
        page+=f'<section><h2>{esc(group["title"])}</h2><p>本批费用及预留：{group["settlement"]["cost_and_reservations_cny"]:.8f}元，未结算请求：{group["settlement"]["unresolved_request_count"]}。</p>'
        for case in group['cases']:
            page+=f'<h3>{esc(case["label"])} · {"合成反例" if case["synthetic"] else "真实客户原话回放"}</h3><p>原话序列完整：{case["complete"]}</p>'
            for t in case['turns']:
                label=f'第{t["turn"]}轮' if t['turn'] else '定时评估'
                page+=f'<details><summary>{label}：{esc(t["customer"])}</summary><pre>{esc(t["reply"])}</pre><p>执行：{esc(t["job_status"])} / {esc(str(t["action"]))}；工具：{esc(", ".join(t["tool_names"]))}</p></details>'
        page+=f'<details><summary>原始依据与资料修改</summary><pre>{esc(json.dumps(group["source_review"],ensure_ascii=False,indent=2))}</pre></details></section>'
    page+='''<section><h2>复核结论</h2><p>中文包团：真实#1813能说明四位以上中文包团选项并完成留资交接；英文合成三人→四人场景，三人待核实，四人可选但未确认团期或价格。仅为一条真实原话序列与一条合成反例。</p><p>小费：#1535三次独立回放均说明中文拼团条件未确认，没有再把私人团条款当作该拼团的已知收费；英文E10反例保留导游、司机各每人每天30元、自愿且未含在团费中的依据。这个狭窄目标有改善，不等于整段接待已经最终验收。</p><p>第一轮仍有泛泛的行业惯例描述；第三轮额外展开私人团总额并重问服务选择，回复普遍偏长。这些与原先直接断言目标拼团不强制收费分开评价，保留业务抽审意见空间。联系方法与两项资料修正已合并编译，但尚未做合并候选完整模型验收。</p></section><section><h2>整体边界</h2><p>开发复核不等于业务批准。历史客户的后续原话不是对新回复的真实反应，合成反例不是新的真实客户，重复回放不增加独立场景数。所有展示及交接均为演练，没有外部发送。</p><p>日期与交通含义、其他私人团资料在主动跟进中的范围、完整线路／语言覆盖、30分钟并发和发布验收仍未完成。候选保留本地，不切换默认Beta。本次免费专项29项通过，既有完整程序回归为1,143项通过；不能把局部资料修复当作全产品验收。</p></section></html>'''
    path.with_suffix('.html').write_text(page,'utf8')
    print(json.dumps({'groups':len(groups),'runs':sum(len(g['cases']) for g in groups),
                      'customer_turns':sum(bool(t['turn']) for g in groups for c in g['cases'] for t in c['turns'])}))


if __name__=='__main__':build()
