"""Compare closed local trials, preserving guest history and actual displays."""
from pathlib import Path
import sqlite3
import json

from scripts.advisor_comparison_20261215 import ROOT, CASES, CONTINUE, DESK, RECHECK, SOCIAL, read, write
from scripts.advisor_replay_20261215 import TAG, render


def build(reviews):
    base=(ROOT/'顾问实测回放-1215.html').read_text('utf8')
    head,body=base.split(TAG)
    src,tail=body.split('</script>',1)
    payload=json.loads(src)
    evidence={}
    for folder,label in [(DESK,'第一批'),(CONTINUE,'第二批'),(SOCIAL,'第三批')]:
        candidate=read(folder/'trial/candidate.json')
        prior=read(DESK/'trial/candidate.json')
        if not candidate['trial_only'] or candidate['catalog']!=prior['catalog'] or candidate['model_spec']!=prior['model_spec']:
            raise ValueError('Different catalogue, model or environment')
        media={m['id']:m['sha256'] for m in candidate['catalog']['materials']}
        summary=dict(release=candidate['digest'],settlement=read(folder/'settlement.json'),cases={})
        evidence[label]=summary
        if folder==CONTINUE:
            if read(RECHECK/'trial/candidate.json')!=candidate:
                raise ValueError('Recovery changed candidate')
            summary['recheck_settlement']=read(RECHECK/'settlement.json')
        with (sqlite3.connect((folder/'replays.db').resolve().as_uri()+'?mode=ro',uri=True) as db,
              sqlite3.connect((RECHECK/'replays.db').resolve().as_uri()+'?mode=ro',uri=True) as fresh):
            for thread in payload['threads']:
                case=thread['id']
                tape=read(folder/f'trial/D/{case}-B-1.json')
                initial=read(ROOT/f'advisor-20261215-retest/trial/D/{case}-B-1.json')
                inputs=[r['input'] for r in tape['dialogue'] if 'input' in r]
                expected=[r['input'] for r in initial['dialogue'] if 'input' in r]
                if folder==CONTINUE and case==1674:
                    expected=expected[:4]
                if inputs!=expected:
                    raise ValueError('Different guest turns')
                previous=thread['versions'][0]
                if folder==DESK:
                    previous['label']='改造前'
                source=db
                if folder==CONTINUE and case==1674:
                    if not tape.get('failure','').startswith('ConnectError') or tape['pending']['turn']!=5:
                        raise ValueError('Unexpected previous attempt')
                    summary['previous_attempt']=dict(case=case,completed=len(tape['dialogue']),failure='ConnectError')
                    tape=read(RECHECK/'trial/D/1674-B-1.json')
                    if [r['input'] for r in tape['dialogue'] if 'input' in r]!=[r['input'] for r in initial['dialogue'] if 'input' in r]:
                        raise ValueError('Different guest sequence after interruption')
                    source=fresh
                turns=render(source,tape,previous,media)
                counts=dict(guests=0,scheduled=0,calls=0,tools=0,waits=0,contact_reviews=0,
                            handoffs=0,internal_checks=0,images=0,seconds=[])
                for turn,r in zip(turns,tape['dialogue'],strict=True):
                    counts['guests' if 'input' in r else 'scheduled']+=1
                    counts['tools']+=len(r['tool_evidence'])
                    counts['calls']+=len(r['metrics']['model_calls'])
                    counts['seconds'].append(r['metrics']['total_seconds'])
                    events=[]
                    for x in turn['items']:
                        if 'image' in x:
                            if x['image'] not in payload['images']:
                                raise ValueError('Image not present')
                            counts['images']+=1
                        if 'text' in x:
                            x['text']=x['text'].replace('+1 202 555 0146','〔测试号码已遮挡〕')
                    for op in r['tool_evidence']:
                        result=op['result']
                        if result.get('status')!='success':
                            continue
                        purpose=result.get('desk_request',{}).get('purpose')
                        if purpose=='review_contact':
                            counts['contact_reviews']+=1
                            events.append('联系资料待核对 · 继续答疑')
                        if purpose=='verify_request':
                            counts['internal_checks']+=1
                            events.append('核实事项已登记 · 未确认开始')
                        if op['name']=='handoff':
                            counts['handoffs']+=1
                    if r['terminal_action']=='wait':
                        counts['waits']+=1
                        events.append('主动等待 · 本轮未发消息')
                    if events:
                        turn['event']=' / '.join(dict.fromkeys(events))
                summary['cases'][case]=counts
                review=reviews[label][str(case)]
                if any(not 1<=n<=len(turns) for n,*_ in review['notes']):
                    raise ValueError('Note out of range')
                thread['versions'].insert(0,dict(label=label,turns=turns,**review))
        if set(summary['cases'])!=set(CASES):
            raise ValueError('Missing case')
    for number,title in [(981501,'核价与真人接手'),(981502,'英语原平台答疑')]:
        versions=[]
        guest_inputs=None
        for folder,label in [(SOCIAL,'合成复测'),(RECHECK,'合成验证')]:
            tape=read(folder/f'trial/D/{number}-B-1.json')
            inputs=[dict(guest=r['input']) for r in tape['dialogue'] if 'input' in r]
            if guest_inputs is not None and inputs!=guest_inputs:
                raise ValueError('Changed challenge')
            guest_inputs=inputs
            with sqlite3.connect((folder/'replays.db').resolve().as_uri()+'?mode=ro',uri=True) as synthetic:
                turns=render(synthetic,tape,dict(turns=inputs),media)
            for turn,row in zip(turns,tape['dialogue'],strict=True):
                if row['terminal_action']=='wait':
                    turn['event']='等待 · 无新消息'
                if row['terminal_action']=='work_status':
                    turn['event']='按工作台凭据生成进度说明'
                if any(i.get('image') and i['image'] not in payload['images'] for i in turn['items']):
                    raise ValueError('Unknown test image')
            review=reviews[label][str(number)]
            if any(not 1<=n<=len(turns) for n,*_ in review['notes']):
                raise ValueError('Note out of range')
            versions.append(dict(label=label,turns=turns,**review))
        payload['threads'].append(dict(name=title,id=number,real=False,versions=versions))
    head=head.replace('顾问回放 · 12 月 15 日','接待改造 · 三批对照').replace(
        '历史输入用于重放，未发给真实客户','历史输入用于重放，未发给真实客户<br><a href="线路接待核对-1215.html">查看线路与核价能力 ↗</a>')
    encoded=json.dumps(payload,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
    if '555 0146' in encoded:
        raise ValueError('Check synthetic phone masking')
    (ROOT/'销售接待对照-1215.html').write_text(head+TAG+encoded+'</script>'+tail,encoding='utf8')
    write(SOCIAL/'outcomes.json',evidence)
    for label,v in evidence.items():
        print(label,{key:sum(c[key] for c in v['cases'].values()) for key in counts if key!='seconds'})


if __name__=='__main__':
    build(read(Path(__file__).with_suffix('.json')))
