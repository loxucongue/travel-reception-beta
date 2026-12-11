"""Private, readable comparison from public replies and execution evidence only."""
import html,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/lifecycle-20261211';BATCH=OUT/'calibration'
def read(p):return json.loads(p.read_text('utf8'))
def text(v):return html.escape(str(v))

def main():
    pages=[];inventory=[]
    for path in sorted(BATCH.rglob('*-B-1.json')):
        d=read(path);case=d['case'];variant=str(path.parent.relative_to(BATCH))
        steps=[t for t in d['dialogue'] if 'input' in t]
        inventory.append({'candidate':variant,'case':case['source_conversation_id'],'turns':len(steps),'complete':d.get('customer_tape_complete',False),'failure':d.get('failure')})
        lines=[f'<h2>{text(variant)} · #{case["source_conversation_id"]}</h2>',f'<p>{text(case.get("review_focus",""))}</p>']
        terminal=path.with_name(path.stem+'-terminal.json')
        dialogue=d['dialogue']+(read(terminal).get('new_events',[]) if terminal.exists() else [])
        for t in dialogue:
            if 'input' not in t:
                lines.append(f'<details><summary>后台任务 {text(t.get("background_task",{}))}</summary><pre>{text(t.get("output",t.get("result","")))}</pre></details>');continue
            lines.extend([f'<h3>第 {t["source_turn"]} 轮</h3>',f'<p class="guest">{text(t["input"])}</p>',f'<pre>{text(t.get("output",""))}</pre>'])
            evidence=[]
            for tool in t.get('tool_evidence',[]):
                evidence.append({'name':tool['name'],'arguments':tool['arguments'],'status':tool['result'].get('status')})
            lines.append('<details><summary>工具、沟通状态与需求</summary><pre>'+text(json.dumps({'tools':evidence,'communication':t.get('communication'),'trip':t.get('trip')},ensure_ascii=False,indent=2))+'</pre></details>')
        lines.append('<details><summary>历史公开回复（旧产品条件不作为当前标准；归因可能仅为推断）</summary>')
        for e in case['timeline']:
            if not e['private'] and e['text']:
                lines.append(f'<p><b>{text(e["direction"])} · {text(e["attribution"])}</b> {text(e["timestamp"])}</p><pre>{text(e["text"])}</pre>')
        lines.append('</details>');pages.append('\n'.join(lines))
    doc='''<!doctype html><html lang="zh"><meta charset="utf-8"><title>真实生命周期对照 · 私有资料</title><style>body{max-width:1100px;margin:auto;padding:24px;font:16px/1.7 system-ui;color:#253244}pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f5f7fa;padding:14px}h2{border-top:3px solid #26706a;padding-top:20px}.guest{background:#e8f4ef;padding:12px}summary{cursor:pointer}</style><h1>真实客户生命周期对照</h1><p>受限业务资料。只展示可见答复、工具动作及业务状态，不展示内部推理。旧版答复并非标准答案，原始附件未获取；合成后续未混入真实消息。候选完成不等于评审通过。</p>'''+''.join(pages)+'</html>'
    (OUT/'casebook-private.html').write_text(doc,'utf8')
    (OUT/'run-inventory.json').write_text(json.dumps(inventory,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(inventory,ensure_ascii=False))

if __name__=='__main__':main()
