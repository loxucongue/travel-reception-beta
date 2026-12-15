"""Build a private comparison from recorded replies and actual rehearsal receipts."""
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
from pathlib import Path
import sqlite3

from scripts.advisor_comparison_20261215 import CASES, FOCUS, LEAN, NODES, RETRY, RHYTHM, ROOT, read

SOURCE=RETRY/'trial/D'
TAG='<script type="application/json" id="data">'
LOCAL=timezone(timedelta(hours=8))


def cards(db,tool,media):
    result=tool['result']
    if tool['name']!='present' or result.get('status')!='success' or result.get('already_presented'):
        return
    if result.get('delivery_confirmed'):
        raise ValueError('Expected simulation only')
    for item in result.get('items',[]):
        if item['kind']=='material':
            yield dict(image=media[item['material_id']])
        else:
            yield dict(text=item['value'])
    for card in result.get('cards',[]):
        for mid in card.get('material_ids',[]):
            yield dict(image=media[mid])
    if result.get('kind')!='reply' or not result.get('presentation_id'):
        return
    record=db.execute("SELECT payload FROM records WHERE id=? AND kind='presentation'",
                      (result['presentation_id'],)).fetchone()
    if not record:
        raise ValueError('Missing presentation')
    presentation=json.loads(record[0])
    if presentation.get('kind')!='quote':
        raise ValueError('Unknown receipt')
    quoted=presentation['quotation']
    prices=[]
    for key in ('offers','conditional_offers','references','conditional_references'):
        for offer in quoted.get(key,[]):
            item={k:offer.get(k) for k in ('amount','currency','unit','party_min','party_max','valid_from','valid_until')}
            item['type']={'shared':'拼团','private':'包团'}.get(offer.get('group_type'),'参考')
            conditions=offer.get('eligibility',{})
            if (conditions.get('weekdays') and item['valid_from'] and item['valid_until']
                    and conditions.get('minimum_notice_days')==0):
                start=date.fromisoformat(item['valid_from'])
                span=(date.fromisoformat(item['valid_until'])-start).days
                if 0<=span<=60:
                    dates=[start+timedelta(days=n) for n in range(span+1)]
                    item['dates']=[d.isoformat() for d in dates if d.weekday() in conditions['weekdays']
                                   and d.isoformat() not in conditions.get('excluded_dates',[])]
            prices.append(item)
    yield dict(prices=prices)


def render(db,tape,previous,media):
    if tape.get('pending') or tape.get('failure') or not tape.get('customer_tape_complete'):
        raise ValueError('Incomplete replay')
    turns=[]
    prior=[r['guest'] for r in previous['turns'] if r.get('guest')]
    for row in tape['dialogue']:
        waiting=row.get('job_status')=='cancelled' and row.get('terminal_action')=='awaiting_human'
        if row['metrics'].get('sent') or row.get('error') or (row.get('job_status')!='completed' and not waiting):
            raise ValueError('Unexpected message result')
        items=[]
        at=datetime.fromisoformat(row['business_time']).astimezone(LOCAL).strftime('%m月%d日 %H:%M')
        turn=dict(who='agent',items=items,at=at)
        if 'input' in row:
            if not prior:
                raise ValueError('Unexpected guest turn')
            turn['guest']=prior.pop(0)
        else:
            turn['scheduled']=True
        for call in row['tool_evidence']:
            items.extend(cards(db,call,media))
        if row['output']:
            items.append(dict(text=row['output']))
        if row.get('terminal_action')=='handoff':
            turn['event']='演练交接 · 未实际联系'
        if waiting:
            if items or not any(r.get('event')=='演练交接 · 未实际联系' for r in turns):
                raise ValueError('Unexpected cancellation')
            turn['event']='演练已转人工 · AI 没有回复'
        if not items and not turn.get('event'):
            turn['event']='本轮未展示消息'
        turns.append(turn)
    if prior:
        raise ValueError('Guest input missing')
    return turns


def closing_report():
    tape=read(SOURCE/'1674-B-1.json')['dialogue']
    original=tape[11]
    guest=escape(original['input'])
    blocks=[]
    for folder,label,indices in [
            (NODES,'收尾与答疑分开说明',(1,4)),
            (RHYTHM,'增加简短回应的例子',(1,4)),
            (LEAN,'保留例子，移除预载产品与旧查询',(1,4))]:
        replies=[]
        for index in indices:
            node=read(folder/f'{index}.json')
            source=read(Path(node['source']))
            if (node['turn']!=12 or node['executed'] or
                    not source['body']['messages'][-1]['content'].endswith(original['input']) or
                    any(e['type']=='tool' for e in node['events'])):
                raise ValueError('Not a standalone text reply')
            replies.append(''.join(e['text'] for e in node['events'] if e['type']=='text'))
        blocks.append('<article><h2>'+label+'</h2>'+''.join(
            f'<small>第 {i} 次独立生成</small><p>{escape(text)}</p>'
            for i,text in enumerate(replies,1))+'</article>')
    page="""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><link rel="icon" href="data:,">
<title>同一句话，六次实测 · #1674</title>
<style>
*{box-sizing:border-box}body{background:#eff4f3;color:#183434;font:16px/1.6 system-ui,sans-serif;margin:0}
main{max-width:1080px;margin:auto;padding:20px}header{max-width:660px;margin:0 auto 22px}
h1{font-size:25px;margin:10px 0}small{font-size:13px;color:#476665}a{color:#096555}
section{display:grid;gap:16px;grid-template-columns:repeat(3,minmax(0,1fr))}
article{background:white;padding:16px;border-radius:16px}h2{font-size:16px;min-height:52px;margin:0 0 10px}
p{background:#cff1e2;white-space:pre-wrap;border-radius:16px 16px 4px 16px;margin:6px 0 16px auto;padding:12px;width:fit-content;max-width:92%}
.guest{background:white;border-radius:16px 16px 16px 4px;margin-left:0}footer{max-width:680px;margin:20px auto}
@media(max-width:760px){section{grid-template-columns:1fr}main{padding:14px}h2{min-height:0}}
</style>
<main><header><a href="顾问实测回放-1215.html#1674-12">‹ 查看 #1674 完整回放</a>
<h1>同一句话，六次实测</h1>
<small>12 月 15 日 · Flash · 独立重放第 12 轮，以下各条为互相独立的回答。</small>
<p>PREVIOUS</p><p class="guest">GUEST</p>
客户已经表示要和朋友商量。上一条刚答应有消息再回复，此时回应一下就够了。</header>
<section>BLOCKS</section>
<footer>六次生成都继续补充了提醒或说明。中间一组还重新介绍了行程，把估计的到达时间说成确定日期。仅减少预载资料也没有稳定解决重复收尾。<br>
<small>固定原有对话和工具，只比较当前回复。没有执行后续动作，也没有发给客户。</small></footer></main></html>"""
    page=page.replace('PREVIOUS',escape(tape[10]['output'])).replace('GUEST',guest).replace('BLOCKS',''.join(blocks))
    (ROOT/'收尾实测-1215.html').write_text(page,encoding='utf8')


def generate(reviews):
    page=(ROOT/'聊天回放.html').read_text('utf8')
    head,raw=page.split(TAG,1)
    data,tail=raw.split('</script>',1)
    payload=json.loads(data)
    files=read(ROOT/'聊天回放.json')['threads']
    source={r['id']:r['versions'][0]['file'] for r in files}
    media={m['id']:m['sha256'] for m in read(SOURCE/'catalog.json')['materials']}
    payload['threads']=[r for r in payload['threads'] if r['id'] in CASES]
    if len(payload['threads'])!=len(CASES):
        raise ValueError('Incomplete comparison')
    with sqlite3.connect((RETRY/'replays.db').resolve().as_uri()+'?mode=ro',uri=True) as db:
        for thread in payload['threads']:
            case=thread['id']
            tape=read(SOURCE/f'{case}-B-1.json')
            previous=thread['versions'][0]
            if ([r['input'] for r in tape['dialogue'] if 'input' in r]!=
                    [r['input'] for r in read(ROOT/source[case])['dialogue'] if 'input' in r]):
                raise ValueError('Guest timeline differs')
            turns=render(db,tape,previous,media)
            for turn in turns:
                for item in turn['items']:
                    if 'image' in item and item['image'] not in payload['images']:
                        raise ValueError('Image missing')
            review=reviews[str(case)]
            if any(not 1<=r[0]<=len(turns) for r in review['notes']):
                raise ValueError('Review link out of range')
            previous['label']='上轮'
            thread['versions']=[dict(label='本轮',turns=turns,**review),previous]+[
                r for r in thread['versions'] if r.get('old')]
    if 'focus' in reviews:
        tape=read(FOCUS/'trial/D/1674-B-1.json')
        first=read(SOURCE/'1674-B-1.json')
        if ([r.get('input') for r in tape['dialogue'] if 'input' in r]!=
                [r.get('input') for r in first['dialogue'] if 'input' in r]):
            raise ValueError('Focus replay has a different timeline')
        thread=next(r for r in payload['threads'] if r['id']==1674)
        with sqlite3.connect((FOCUS/'replays.db').resolve().as_uri()+'?mode=ro',uri=True) as focus:
            turns=render(focus,tape,thread['versions'][0],media)
        for turn in turns:
            for item in turn['items']:
                if 'image' in item and item['image'] not in payload['images']:
                    raise ValueError('Missing focus replay media')
        thread['versions'][0]['label']='初测'
        thread['versions'][1]['label']='上轮基线'
        thread['versions'].insert(0,dict(label='复测',turns=turns,**reviews['focus']))
    head=head.replace('顾问对话回放','顾问回放 · 12 月 15 日').replace('本地演练 · 联系信息已遮挡','12 月 15 日 · Flash 演练 · 已脱敏')
    tail=tail.replace('这条记录没有可还原的报价档位','暂无适用价目，需要另行核价')
    text=json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    (ROOT/'顾问实测回放-1215.html').write_text(head+TAG+text+'</script>'+tail,encoding='utf8')


if __name__=='__main__':
    generate(read(Path(__file__).with_suffix('.json')))
    closing_report()
