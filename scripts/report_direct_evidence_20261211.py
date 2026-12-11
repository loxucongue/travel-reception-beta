"""Keep planned replies distinct from executed/delivered customer messages."""
import html
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
REVIEWS={
    'A-1':('可用但可润色','保留出发窗口、区分当地结束与实际回程；解释重复且一次追问较多。未验证对客交付。'),
    'A-2':('可用但可润色','按出发日期推算结束日期，没有再把20日当作回程期限；四人可行与费用待核的表述仍应避免被理解为成团保证。'),
    'A-3':('明显影响接待','客户已明确是出发区间，仍追问是否整个六天假期；若仅六天，又建议九天版，不能解决其假设中的时间限制。'),
    'B-1':('明显影响接待','展开资料后仍重新追问已明确的出发含义，没有证明展开形式稳定改善理解；没有错误报价或实际发送。'),
    'B-2':('可用但可润色','按出发日推算当地结束日，保留交通未知；回复较长，四人接近整团人数与沟通弹性不是确定的承接依据。'),
    'B-3':('未完成回答，暂不评分','只选择检索花期。诊断不执行下一工具，因此不能记作接待失败或完整成功。'),
}


def build():
    batch=ROOT/'private/advisor-direct-evidence-20261211'
    results=[]
    for path in sorted((batch/'results').glob('departure-*.json')):
        if path.name.endswith('-request.json'):continue
        value=json.loads(path.read_text('utf8'))
        key=f'{value["arm"]}-{value["repeat"]}'
        planned=[]
        for tool in value['tools']:
            args=json.loads(tool['arguments'])
            if tool['name']=='present' and args.get('customer_message'):
                planned.append(args['customer_message'])
        results.append({'arm':value['arm'],'repeat':value['repeat'],'review':REVIEWS[key],
            'text_output':value['output'],'planned_customer_messages':planned,
            'next_tools':[{ 'name':t['name'],'arguments':json.loads(t['arguments'])} for t in value['tools']],
            'elapsed_seconds':value['elapsed_seconds'],'executed':False})
    settlement=json.loads((batch/'settlement.json').read_text('utf8'))
    result={'status':'diagnostic_no_runtime_adoption','source':'One real #1495 frozen node, A/B each three repetitions',
        'variable':'Only lossless input representation; original methods, source facts, history and tool contracts retained.',
        'limitations':['One next-response node, not six independent cases or lifecycles. Prior recorded ephemeral reasoning unavailable to both arms.',
            'Tool calls recorded but not executed; a planned invitation is not a sent invitation. B3 has no final reply to grade.',
            'Small sample with observable baseline variance; no general model quality or causal superiority claim.'],
        'char_counts':json.loads((batch/'inputs.json').read_text('utf8'))['departure']['chars'],
        'settlement':settlement,'results':results}
    dest=ROOT/'docs/advisor-direct-evidence-20261211'
    dest.with_suffix('.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    esc=html.escape
    body='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>引用展开与回复质量对照</title><style>body{max-width:980px;margin:36px auto;padding:0 20px;font:17px/1.7 system-ui}section{padding:22px;background:#f4f7fb;border-radius:12px;margin:20px 0}pre{white-space:pre-wrap;overflow-wrap:anywhere;font:inherit}summary{cursor:pointer}</style><h1>输入引用展开对照 · 2026-12-11</h1><section><h2>结论：不采用为质量修复</h2><p>仅将来源及工具内容的引用编号完整还原；模型、事实、客户原话、接待方法均不变。输入从86,968字符增加到98,549字符。免费测试证明内容可还原，但这不等于模型效果相同或更好。</p><p>同一真实节点每组重复三次。原输入与展开输入都有重复澄清；原输入还有“假设六天假期却建议九天产品”的问题。展开组一次继续检索，尚无最终回答可评。不能据此宣布任何一组稳定更好。</p><p>全部仅记录模型下一步，不执行工具、不发送消息，不是六个独立案例或完整生命周期。以下“拟发送内容”不是实际送达记录。两组都未带入原始未保存的临时推理内容。</p></section>'''
    for row in results:
        body+=f'<section><h2>{row["arm"]}-{row["repeat"]}：{esc(row["review"][0])}</h2><p>{esc(row["review"][1])}</p>'
        if row['text_output']:body+='<details><summary>模型文本输出</summary><pre>'+esc(row['text_output'])+'</pre></details>'
        for text in row['planned_customer_messages']:body+='<details><summary>工具参数中的拟发送内容（未执行）</summary><pre>'+esc(text)+'</pre></details>'
        if not row['planned_customer_messages']:body+='<pre>'+esc(json.dumps(row['next_tools'],ensure_ascii=False,indent=2))+'</pre>'
        body+='</section>'
    body+=f'<section><h2>费用与边界</h2><p>本批{settlement["known_cost_cny"]:.8f}元，未结算请求0。首批50元累计38.90069312元，剩余11.09930688元；其余150元仍未分配。主程序、默认版本、服务器均未因本诊断变动。</p></section></html>'
    dest.with_suffix('.html').write_text(body,'utf8')
    print('Six next-response records reviewed; no runtime adoption.')


if __name__=='__main__':build()
