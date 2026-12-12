"""Private business review of redacted fixed nodes. Never a sales conversion report."""
from html import escape
from scripts.advisor_continuity_trial import BATCH,WORK,read

NOTES={
 870:('朋友还在考虑','11 日线路，2～3 人，上一轮询问餐食并提到朋友 70 岁。历史中已有联系邀请。',
      '有用，但仍需修订','已关联客户原话，未再次索要联系方式。语气有些替客人下判断。资料写的是参考住宿，不能当作订房确认。此处没有查到“全程最高一晚”的比较依据。'),
 1535:('小费怎么算','9 日线路，两位，出行时间灵活。当前产品的已审费用项目只列出小费不含，未提供金额、是否必付或收款人。',
       '首测有事实问题，复测仍可补充','首测连续两次误填展示参数，随后一边说付给指定人员，一边说收款人未知。修正后直接引用待核范围，省略了可以确认的“不含小费”。原系统曾给过具体金额，不能当作这份产品的现行依据。后续已增加同一工具里的费用范围选项，尚未再次付费复测。'),
 1908:('客户要求停止主动联系','误点广告，明确表明暂时没有出国打算。',
       '拒联已落实，文字可收短','工具已写入拒绝主动联系。第一句就能完成承接，后续线路推介可以省略。演练没有向客户发送消息。')
}
HEAD="""<!DOCTYPE html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>接待 2.0 · 同一条问题，逐句对照</title>
<style>
*{box-sizing:border-box}body{max-width:1090px;margin:0 auto;padding:30px 5vw 70px;background:#f3f6fa;color:#1c3345;font:16px/1.65 system-ui,sans-serif}
header{padding:23px 27px;background:#123853;color:white;border-radius:16px}h1{font-size:clamp(21px,4vw,32px);margin:10px 0}h2{font-size:22px;margin-top:38px}h3{font-size:16px;color:#1a685d;margin:0}
p{margin:8px 0}small{color:#63788b}article{background:white;border-radius:12px;padding:20px;border:1px solid #dae4ec}
blockquote{white-space:pre-wrap;margin:14px 0 0}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(265px,100%),1fr));gap:12px}
.q{margin:16px 0;padding:12px 16px;background:#d8f0e8;border-left:4px solid #158174;white-space:pre-wrap}
details{margin:14px 0;padding:13px 17px;background:#fff7e8;border-radius:10px}
summary{cursor:pointer;color:#76521f;font-weight:600}textarea,select,button{padding:10px;border:1px solid #c2d2e1;border-radius:7px;font:inherit;max-width:100%}textarea{display:block;width:100%;margin-top:12px}button{color:white;background:#156558;cursor:pointer}footer{margin-top:32px}
</style>
<header>CHINA2GO　/　内部演练　/　2026.12.12<h1>同一条客户问题，顾问会怎么接？</h1>
三段真实历史 · 四次 Flash 答复 · 无真实发送<br>先看问题是否回答清楚，再看这一步有没有帮助。原系统回复只作服务风格参照。</header>
<p>每个节点都使用客户当时可见的历史。原回复仅取下一条公开 AI 文字，排除日后跟进。复测只对指定问题重新生成，不能推断客户会留下联系方式。以下为内部材料，请勿对客转发。</p>
"""
TAIL="""<footer><button id="save">导出我的复核意见</button><p>本页离线使用。复核意见仅在本页暂存，关闭前请导出。导出文件不带原对话。</p></footer>
<script>
document.getElementById('save').onclick=()=>{
const rows=Array.from(document.querySelectorAll('form')).map(f=>({case:f.id,...Object.fromEntries(new FormData(f))}))
const a=document.createElement('a'); a.href=URL.createObjectURL(new Blob([JSON.stringify(rows,null,2)],{type:'application/json'})); a.download='advisor-review.json';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000)
}
</script></html>"""


def main():
    page=HEAD
    cases={c['source_conversation_id']:c for c in read(BATCH/'advisor/cases.json')}
    for cid,turn in [(870,5),(1535,3),(1908,3)]:
        case=cases[cid]
        title,background,grade,comment=NOTES[cid]
        question=case['turns'][turn-1]
        next_event=next(x for x in case['timeline'] if x['timestamp']>case['turn_times'][turn-1] and not x['private'])
        assert next_event['attribution']=='ai' and next_event['direction']=='outgoing'
        page+=f'<h2>#{cid}　{title}</h2><p>{background}</p><div class="q">{escape(question)}</div><section>'
        page+=f'<article><h3>1.0 · 当时的第一条回复</h3><blockquote>{escape(next_event["text"])}</blockquote></article>'
        for variant in ('advisor','repair'):
            path=BATCH/variant/'D'/f'node-{cid}-{turn}-r1.json'
            if not path.exists():
                continue
            item=read(path)
            assert item['input']==question and item['status']=='recorded'
            response=item['response']
            assert response['job_status']=='completed'
            stats=response['metrics']
            version=read(path.parent/'manifest.json')['digest'][:8]
            page+=f'<article><h3>2.0 · 候选 {version}</h3><small>{stats["total_seconds"]:.1f} 秒 · 工具 {stats["tool_calls"]} 次</small><blockquote>{escape(response["output"])}</blockquote></article>'
        page+=f'</section><details><summary>展开开发复核 · {grade}</summary>{comment}</details>'
        page+=f'<form id="case-{cid}"><select name="quality"><option>待评</option><option>可用</option><option>可用但可润色</option><option>明显影响接待</option><option>不可接受</option></select> <select name="pace"><option>节奏待评</option><option>有帮助</option><option>可以少说一点</option><option>感到被催促</option></select><textarea name="alternative" placeholder="哪些话需要调整？换成你会怎么接？请勿填写联系方式"></textarea></form>'
    result=WORK/'接待对照与复核.html'
    result.write_text(page+TAIL,'utf8')
    print(result)


if __name__=='__main__':
    main()
