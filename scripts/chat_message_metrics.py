"""Offline style observations, never imported by the reception runtime."""
from collections import Counter
from math import ceil
from statistics import median
import re


# Flag likely markup for review. Ordinary dashes in dates, emojis, phone
# prefixes, customer IDs and single asterisks are not a formatting failure.
MARKUP = re.compile(
    r'(?m)^[ \t]*(?:#{1,6}\s|[-*+]\s|>\s|\|.*\|[ \t]*$)'
    r'|\*\*[^*\n]+\*\*|__[^_\n]+__|\x60[^\x60]+\x60|\[[^]\n]+\]\(https?://')


def describe(texts):
    values = [s.strip() for s in texts if s and s.strip()]
    sizes = sorted(map(len, values))
    return dict(count=len(sizes), median=median(sizes) if sizes else None,
                p90=sizes[ceil(.9*len(sizes))-1] if sizes else None,
                markdown_candidates=sum(bool(MARKUP.search(s)) for s in values),
                multiple_question_marks=sum(s.count('?')+s.count('？')>1 for s in values))


def historic_stats(cases):
    messages, bursts = [], []
    for case in cases:
        burst = []
        for event in case['timeline']:
            if event['private']:
                continue
            text = event['text'].strip()
            if event['direction']=='outgoing' and event['attribution']=='ai':
                if text and not event['attachment_count']:
                    messages.append(text)
                    burst.append(text)
            elif burst:
                bursts.append('\n'.join(burst))
                burst = []
        if burst:
            bursts.append('\n'.join(burst))
    return {'plain_messages':describe(messages),
            'singleton_texts':describe(s for s,n in Counter(messages).items() if n==1),
            'consecutive_ai_text':describe(bursts)}


def recorded_replies(folder):
    """Retain explicit waits, cancellations, failures and follow-ups separately."""
    for path in sorted(folder.glob('*/node-*.json')):
        import json
        obj=json.loads(path.read_text('utf8'))
        row=obj.get('response',{})
        yield obj['case'],obj['turn'],obj['repeat'],row


if __name__=='__main__':
    from pathlib import Path
    import json
    root=Path(__file__).resolve().parents[1]/'private'
    print('Live 1.0 source', historic_stats(json.loads((root/'lifecycle-20261211/population-private.json').read_text('utf8'))['cases']))
    for d in (root/'chat-quality-20261212').iterdir():
        if d.is_dir():
            rows=list(recorded_replies(d))
            print(d.name,Counter(r.get('job_status','not recorded') for *_,r in rows),
                  describe(r.get('output') for *_,r in rows))
