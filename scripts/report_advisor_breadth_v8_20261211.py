"""Full newly sampled tapes and concrete gaps, not a global acceptance score."""
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
REVIEWS={
    1813:{'grade':'明显影响接待','finding':'主动提供LINE后，联系方式已保存，但没有handoff记录；后续Ok仍重复询问人数、日期与语言。邀联已发生，顾问承接未完成。',
        'positive':'识别私人包团与拼团区别；收到联系方式后未重复索取。', 'next':'替换联系方式技能，补齐同意顾问接续后的交接及待确认事项；对明确要求继续AI咨询的反例不自动交接。'},
    1535:{'grade':'不可接受（费用条件缺依据）','finding':'当前咨询中文拼团，首句却肯定小费不强制；实际来源只支持英文私人团。后文仅声明金额不能套用，不能消除开头对收费性质的错误泛化。',
        'positive':'未编造团费金额；已邀联后追问小费时没有再次索取联系方式。','next':'核对知识的产品适用范围、检索时的目标产品与结果表达。既有来源备注未稳定阻止串用；不增加关键词拦截。'},
    1468:{'grade':'可用但可润色','finding':'能保留一月未定，不编造价格；客户说有需要再加LINE后未继续索取账号。存在较多内部缺项说明和冗长承接，按现行标准不单独否决。',
        'positive':'未把考虑当成必须立刻留资；未把未来可能加好友记成已留资。','next':'保留等待空间，简化不必要的内部说明。此回放没有证明长期沉默触达或真实转化。'},
    1594:{'grade':'可用但仍有需核对的承接表述','finding':'行动不便回答区分了拼团与私人团调整能力，并建议医生评估，没有把供氧当成消除高反。开头“可以”及前轮“不會因為人少就走不了”容易被理解为确定承接，应在具体承接条件核实前收紧；本审查不认定已承诺某个班期成团。',
        'positive':'说明步行、楼梯、海拔与固定拼团节奏，未保证身体适合。','next':'核对产品承接条件，不把私人团可调整性提升为拼团权益；健康及无障碍仍应逐人核实。'},
}


def build():
    folder=ROOT/'private/advisor-breadth-v8-20261211'
    cases=[]
    for number,review in REVIEWS.items():
        raw=json.loads((folder/f'{number}-B-1.json').read_text('utf8'))
        turns=[{'turn':t.get('source_turn'),'customer':t.get('input','（定时评估，无客户新消息）'),'reply':t['output'],
            'action':t.get('terminal_action'),'communication':t.get('communication',{}),
            'job_status':t['job_status']} for t in raw['dialogue']]
        cases.append({'conversation':number,'complete_customer_tape':raw['customer_tape_complete'],'review':review,'turns':turns})
    result={'status':'not_accepted_not_deployed','cases':cases,
        'scope':'Four historical customer-only tapes, 15 customer turns. New assistant replies; later historical customer words are not reactions to these replies. Not four real conversions.',
        'reviewer':'Agent-assisted development review, not independent business approval; no fixed-phrase pass criterion.',
        'known_failures_retained':['#1495 departure-window interpretation','#1674 transit/date interpretation'],
        'settlement':json.loads((folder/'settlement.json').read_text('utf8')),
        'ui':{'build':'passed','isolated_login':'passed','deep_link':'/__reception_beta/#/演练?session=timing-review',
            'date_claims':'Beijing arrival unchanged; Tibet departure Jan13 → Jan14 shown separately',
            'mobile':{'width':390,'document_scroll_width':375,'horizontal_overflow':False},
            'desktop_width':1365,'expected_logged_out_me_status':401,
            'scope':'Local synthetic fixture only, no worker or paid model. Not whole-dashboard or deployment acceptance.',
            'screenshots':['output/playwright/timing-v8-desktop-detail.png','output/playwright/timing-v8-mobile-detail.png']}}
    out=ROOT/'docs/advisor-breadth-v8-20261211'
    out.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    esc=html.escape
    body='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>业务承接补充回放</title><style>body{max-width:1000px;margin:36px auto;padding:0 20px;font:17px/1.7 system-ui}section{background:#f4f7fb;border-radius:12px;padding:22px;margin:20px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}summary{cursor:pointer}</style><h1>业务承接补充回放 · 2026-12-11</h1><section><p>当前日期记忆v2候选，原接待方法及本次HTML资料不变。补测4条真实客户原话，共15轮；没有重跑已知日期失败来累计测试数量。原话后续不是对新回复的真实反应，不计算真实留资转化率。</p><p>结果未通过整体验收。主动留资没有交接，与小费适用范围串用是两个不同问题；冗长、语气和部分重复说明单列为润色，不能全部当作关键失败。已有日期失败仍保留，不用这4条案例覆盖。</p></section>'''
    for case in cases:
        r=case['review'];body+=f'<section><h2>#{case["conversation"]} · {esc(r["grade"])}</h2><p>{esc(r["finding"])}</p><p>有效部分：{esc(r["positive"])}</p><p>下一步：{esc(r["next"])}</p>'
        for t in case['turns']:
            label=f'第{t["turn"]}轮' if t['turn'] else '定时评估'
            body+=f'<details><summary>{label}：{esc(t["customer"])}</summary><pre>{esc(t["reply"])}</pre><p>执行：{esc(str(t["action"]))} · {esc(t["job_status"])}</p><details><summary>联系状态</summary><pre>{esc(json.dumps(t["communication"],ensure_ascii=False,indent=2))}</pre></details></details>'
        body+='</section>'
    body+=f'<section><h2>费用及日期界面</h2><p>本批{result["settlement"]["known_cost_cny"]:.8f}元，未结算请求0；已退还未使用分配。日期界面构建、隔离登录、会话深链接、日期更正展示通过；390像素手机及1365像素桌面检查通过。登录前api/me的401是正常鉴权结果，没有伪称全站验收。</p><p>代码及候选未部署；费用条件、交接方法、日期解释与完整多语言生命周期仍需分别验证。</p></section></html>'
    out.with_suffix('.html').write_text(body,'utf8')
    print(json.dumps({'cases':len(cases),'customer_turns':sum(bool(t['turn']) for c in cases for t in c['turns']),'complete':all(c['complete_customer_tape'] for c in cases)}))


if __name__=='__main__':build()
