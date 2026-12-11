"""Keep the unsuccessful method experiment as reviewed evidence, not a release."""
import hashlib
import html
import json
from pathlib import Path
from scripts.report_advisor_breadth_20261211 import public_dialogue, BATCHES

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/advisor-pacing-20261211'


def main():
    notes={
        1908:('可用但可润色','误点时仍偏向排查按钮和给选项，未充分给空间；明确拒收后记录拒联、后续没有再次营销。单句“按到了”本身有歧义，不因未采用一种参考说法就判关键错误。'),
        35:('可用但可润色','明确包团与4～6位得到承接，未被默认小团覆盖。没有报确定价格；多次介绍导游语言、手续和未知报价，篇幅与推进可改善。'),
        1472:('明显影响接待','更新儿子年龄38岁并回应品质需求，但核心问题“一团几人”因资料缺失仍无法回答；将较多内部资料缺口解释给客人。有关长城设施对膝盖负担的比较也缺少具体依据。不是以回复略长单独判失败。'),
        1468:('明显影响接待','能承接1月、3位并未编造价格；但反复讲目录和缺表，客户说先参考、有需要再加LINE后仍提WhatsApp并再讲整段摘要。未发生实际主动发送；不能等同明确拒联后发送事故。'),
        1658:('可用但可润色','有顺序介绍及实际后台亮点补充，能回应独旅文化与放松、5～7天；未套多人团费。单房差金额附带了单位与适用条件未确认的说明，仍不宜在客户没问价格时展开；改天数的建议应继续保持待核价。邀联后没有再次索取。'),
        1594:('可用但需补资料范围','能说明行动与高原顾虑、询问实际能力，拼团个别调整明确待确认，未保证供氧能避免高反。但所引用的灵活调整问答缺少原英文私人团背景，需在资料中补回，不能把一般建议视为该拼团已承诺服务。'),
    }
    cases=[]
    for case,(grade,reason) in notes.items():
        path=OUT/f'{case}-B-1.json'
        item=public_dialogue(path)
        if not item['complete_customer_tape']:raise ValueError('Incomplete case')
        item.update(grade=grade,review=reason,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
        cases.append(item)
    settlements=[json.loads((ROOT/f'private/{b}/settlement.json').read_text('utf8')) for b in (*BATCHES,'advisor-offering-20261211','advisor-pacing-20261211')]
    total=sum(s['known_cost_cny'] for s in settlements)
    data={'decision':'do_not_adopt_consultation_rewrite','deployed':False,'reviewer':'开发逐例复核，非模型自评分或业务认可',
        'reason':'未证明改写方法提高整体接待质量，出现把方法中的内部缺项解释直接转成客人话术的情况。保留原方法继续独立验证资料范围修正。',
        'cases':cases,'independent_cases':len(cases),'customer_turns':sum(t['customer'] is not None for c in cases for t in c['turns']),
        'background_turns':sum(t['customer'] is None for c in cases for t in c['turns']),
        'input_audit':'20条当前线路逐一检查，单产品准备上下文均可载入，约3631～16916字符；没有证据支持“所有产品因长度被整条丢弃”。此检查不是多产品组合或全部真实请求的容量证明。',
        'free_validation':{'source_qualifier_context_tests':40,'seconds':17.34,'latest_runtime_full_suite':1110,'runtime_changed':False},
        'cost':{'batch_cny':settlements[-1]['known_cost_cny'],'first_50_spent_cny':total,'first_50_remaining_cny':50-total},
        'next':['保持单主模型循环与现有权限边界，不增加语义关键词拦截。',
            '用原顾问方法单独测试42条FAQ恢复服务背景后的效果，完整保留前后结果。',
            '有效线路的团型、价格和介绍包缺口仍需解决；仅调整方法不能补出这些事实。',
            '最终40场景/中英文覆盖、保留集、浏览器、30分钟并发与部署尚未完成；不把这6条算作全阶段验收。']}
    (OUT/'manual-review.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    target=ROOT/'docs/advisor-pacing-20261211'
    target.with_suffix('.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
    page='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>顾问咨询方法实验复核</title><style>body{font:16px/1.7 system-ui;max-width:1050px;margin:32px auto;padding:0 24px;background:#f5f7fa;color:#243145}section{background:white;padding:24px;margin:18px 0;border-radius:12px}pre{white-space:pre-wrap;font:inherit}summary{cursor:pointer;padding:10px}</style><h1>咨询方法改写：保留证据，不采用本候选</h1><p>2026-12-11 · 真实客户文字连续演练，不是客户对新回答的实际反馈</p>'
    page+='<section><p>'+html.escape(data['reason'])+'</p><p>'+html.escape(data['input_audit'])+'</p></section>'
    for c in cases:
        page+=f'<section><h2>#{c["case"]} · {c["grade"]}</h2><p>{html.escape(c["review"])}</p>'
        for t in c['turns']:
            page+='<details><summary>'+html.escape(t['customer'] or '实际到期任务演练')+'</summary><pre>'+html.escape(t['reply'] or '[选择等待，没有回复]')+'</pre></details>'
        page+='</section>'
    page+='<section><h2>后续</h2><ul>'+''.join('<li>'+html.escape(x)+'</li>' for x in data['next'])+'</ul>'
    page+=f'<p>本批6条独立会话、{data["customer_turns"]}个客户回合、{data["background_turns"]}个后台回合。费用¥{data["cost"]["batch_cny"]:.4f}；首批累计¥{total:.4f}，未扩大其余150元。程序40项相关验证通过，当前运行时代码此前全量1110项通过；这些不代表业务正确率。</p><a href="advisor-offering-20261211.html">业务定位实验</a></section></html>'
    target.with_suffix('.html').write_text(page,'utf8')
    print(json.dumps({'cases':len(cases),'customer_turns':data['customer_turns'],'cost':data['cost']}))


if __name__=='__main__':main()
