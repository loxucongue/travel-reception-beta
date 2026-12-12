"""Count first-turn timing in a pinned local export, without sending text anywhere."""
from collections import Counter
from hashlib import sha256
from math import ceil
import json

from beta.replay_timing import timestamp
from scripts.advisor_continuity_trial import PRIVATE,WORK,read,write


def inventory(cases):
    counts=Counter()
    latency=[]
    for row in cases:
        counts['sessions']+=1
        messages=[(timestamp(m['timestamp']),m) for m in row['timeline']
                  if not m['private'] and m['direction'] in ('incoming','outgoing') and (m.get('text') or m.get('attachment_count'))]
        messages.sort(key=lambda p:p[0])
        received=[t for t,m in messages if m['direction']=='incoming']
        if not received:
            counts['missing_customer_time']+=1
            continue
        start=received[0]
        reply=next(((t,m) for t,m in messages if m['direction']=='outgoing' and t>=start),None)
        counts['inbound_events']+=len(received)
        if row['incoming_attachment_count']:
            counts['with_inbound_attachment']+=1
        if len(received)>1:
            seconds=(received[1]-start).total_seconds()
            for limit in (5,10,20,30,60):
                if seconds<=limit:
                    counts['next_within_'+str(limit)]+=1
        if not reply:
            counts['no_observed_reply']+=1
            continue
        when,first=reply
        if first['attribution']=='ai':
            counts['ai_first']+=1
            latency.append((when-start).total_seconds())
        if when==start:
            counts['reply_tied_with_arrival']+=1
        if len(received)>1:
            counts['second_before_first_reply' if received[1]<when else
                   'second_tied' if received[1]==when else 'second_after_first_reply']+=1
        if any(t>when for t in received):
            counts['any_inbound_after_reply']+=1
    latency.sort()
    return dict(counts=counts,ai_first_seconds={f'p{p}':latency[ceil(len(latency)*p/100)-1] if latency else None for p in (50,95)})


def main():
    source=PRIVATE/'lifecycle-20261211/population-private.json'
    fixed=read(WORK/'coverage.json')['history']
    if sha256(source.read_bytes()).hexdigest()!=fixed['source_hash']:
        raise ValueError('Source differs from the scenario inventory')
    cases=json.loads(source.read_text('utf8'))['cases']
    if len({c['source_conversation_id'] for c in cases})!=len(cases):
        raise ValueError('Duplicate conversation')
    result={'all':inventory(cases)}
    for key,total in fixed['strata'].items():
        result[key]=inventory([c for c in cases if min(3,len(c['turns']))==int(key)])
        if result[key]['counts']['sessions']!=total:
            raise ValueError('Changed stratum')
    write(WORK/'arrival-population.json',dict(source= fixed['source_hash'],strata=result,
          scope='Historical event times only. A public outgoing row is not proof of receipt. Includes presets and attachments. No paid replay.'))
    for key,item in result.items():
        print(key,item['counts']['sessions'],item['counts']['next_within_30'],item['counts']['second_before_first_reply'],
              item['counts']['ai_first'],item['ai_first_seconds'])


if __name__=='__main__':
    main()
