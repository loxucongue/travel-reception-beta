"""Offline phone transcript and measured receipts. Requires locally held redacted history."""
from collections import Counter
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
from statistics import median

from scripts.advisor_comparison_20261215 import ROOT as PREVIOUS, SOCIAL, read, write
from scripts.advisor_replay_20261215 import TAG, render
from scripts.sales_gate_20261215 import ROOT


def inspect(folder):
    for name,digest in read(folder/'trial/manifest.json')['files'].items():
        from pathlib import Path
        if sha256(Path(name).read_bytes()).hexdigest()!=digest:
            raise ValueError('Running code or frozen evidence changed: '+name)
    return read(folder/'settlement.json')


def measure(rows):
    incoming=[r for r in rows if 'input' in r]
    times=[r['metrics']['first_effective_seconds'] for r in incoming if r['metrics'].get('first_effective_seconds') is not None]
    actions=Counter(r['terminal_action'] for r in rows if r.get('terminal_action'))
    return dict(inputs=len(incoming),scheduled=len(rows)-len(incoming),visible_count=len(times),
                first_effective_median_seconds=median(times) if times else None,
                longest_seconds=max(times,default=None),actions=dict(actions),
                model_calls=sum(len(r['metrics'].get('model_calls', [])) for r in rows),
                tool_calls=sum(len(r['tool_evidence']) for r in rows),
                welcome_body_chars=len(incoming[0]['output']) if incoming else None)


def build():
    here=ROOT/'pair'
    settlement=inspect(here)
    reviews=read(here/'notes.json')
    html=(PREVIOUS/'销售接待对照-1215.html').read_text('utf8')
    head,res=html.split(TAG)
    data,tail=res.split('</script>',1)
    payload=json.loads(data)
    snap=read(here/'trial/candidate.json')
    old=read(SOCIAL/'trial/candidate.json')
    if (not snap['trial_only'] or any(snap[k]!=old[k] for k in ('catalog','rules','model_spec'))
            or read(here/'trial/cases.json')!=read(SOCIAL/'trial/cases.json')):
        raise ValueError('Different inputs')
    media={m['id']:m['sha256'] for m in snap['catalog']['materials']}
    results={}
    with closing(sqlite3.connect((here/'replays.db').resolve().as_uri()+'?mode=ro',uri=True)) as db:
        for chat in payload['threads']:
            cid=str(chat['id'])
            filename=f'trial/D/{cid}-B-1.json'
            tape=read(here/filename)
            baseline=read(SOCIAL/filename)
            if tape['digest']!=snap['digest'] or not tape['customer_tape_complete']:
                raise ValueError('Invalid run')
            previous=chat['versions'][0]
            turns=render(db,tape,previous,media)
            results[cid]=dict(before=measure(baseline['dialogue']),after=measure(tape['dialogue']))
            for turn,row in zip(turns,tape['dialogue'],strict=True):
                if row['terminal_action']=='wait':
                    turn['event']='本轮等待 · 没有发消息'
                if row['terminal_action']=='work_status':
                    turn['event']='按实际待办状态回复'
                for op in row['tool_evidence']:
                    purpose=op['result'].get('desk_request',{}).get('purpose')
                    if purpose:
                        turn['event']='联系资料已记录 · 未对外联系' if purpose=='review_contact' else '登记核价 · 还没有开始核实的凭据'
                for x in turn['items']:
                    if 'image' in x and x['image'] not in payload['images']:
                        raise ValueError('Missing image')
                    if 'text' in x:
                        x['text']=x['text'].replace('+1 202 555 0146','〔测试号码已遮挡〕')
            review=reviews[cid]
            if any(not 1<=n<=len(turns) for n,*_ in review['notes']):
                raise ValueError('Invalid observation')
            previous['label']='改造前一版'
            chat['versions'].insert(0,dict(label='本轮',turns=turns,**review))
    if len(results)!=6:
        raise ValueError('Expected six comparisons')
    head=head.replace('接待改造 · 三批对照','销售接待 · 同输入对照')
    output=json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    if '555 0146' in output:
        raise ValueError('Check test phone masking')
    (PREVIOUS/'销售验收首批-1215.html').write_text(head+TAG+output+'</script>'+tail,encoding='utf8')
    write(here/'outcomes.json',dict(cases=results,settlement=settlement,digest=snap['digest']))


if __name__=='__main__':
    build()
