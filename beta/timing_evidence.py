"""Check literal calendar evidence without assigning trip meaning to guest text.

Use a small set of unambiguous calendar forms for evidence reconciliation.
Double readings of a slash date remain alternatives, never locale guesses.
Nothing here parses a place, chooses a route or edits a guest statement.
"""
from calendar import monthrange
from datetime import date
import re

from sqlalchemy import select

from beta.db import Record

_MONTH = (r'Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|'
          r'Aug(?:ust)?|Sept?(?:ember)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?')
_NUMBERS = ('jan','feb','mar','apr','may','jun','jul','aug','sep','oct','nov','dec')
_DATES = re.compile(
    r'(?<!\d)(?:(?:(\d{4})年)?(\d{1,2})月(?:\s*(\d{1,2})(?:日|号|號)?)?'
    r'|(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})'
    r'|(\d{1,2})/(\d{1,2})(?:/(\d{4}))?'
    rf'|\b(?:(\d{{1,2}})\s+)?({_MONTH})\b(?:\s+(\d{{1,2}})\b)?(?:,?\s+(\d{{4}}))?)(?!\d)', re.I)
_BOUNDARY = re.compile(r'[\n,，。！？;；]')


def _mentions(text):
    for match in _DATES.finditer(text):
        y,m,d,iy,im,day,a,b,cy,before,name,after,ey = match.groups()
        if name:
            parts = [(ey,_NUMBERS.index(name[:3].lower())+1,before or after)]
        elif a:
            parts = [(cy,a,b),(cy,b,a)]
        elif iy:
            parts = [(iy,im,day)]
        else:
            parts = [(y,m,d)]
        candidates = set()
        for year,month,day in parts:
            y,m,d = int(year) if year else None,int(month),int(day) if day else None
            if 1 <= m <= 12 and (d is None or 1 <= d <= monthrange(y or 2000,m)[1]):
                candidates.add((y,m,d))
        if candidates:
            yield match, candidates


def _same(option, candidates, *, literal=False):
    # Unknown years may support a conditional period, never a confirmed year.
    return any(m==option['month'] and d==option.get('day')
               and (not y or not option.get('year') or y==option['year'])
               and (not literal or not option.get('year') or y)
               for y,m,d in candidates)


def _sources(db,session,trip):
    """The tool trace, a previous answer and a topic label are not guest words."""
    for topic,claim in trip.payload.get('dates',{}).items():
        if claim.get('state') not in ('known','undecided','inferred'):
            continue
        if claim.get('updated_event_revision',0)>session.revision:
            continue
        evidence=claim.get('evidence') or []
        if len(evidence)!=1 or evidence[0].get('source_kind')!='customer_event':
            continue
        origin=evidence[0]
        event=db.get(Record,origin['source_id'])
        words=origin.get('quote','')
        if (event and event.kind=='message' and event.owner==session.id and words.strip()
                and event.payload.get('role')=='user' and not event.payload.get('guest_image')
                and words in event.payload.get('content','')):
            yield topic,claim,event,words


def _changes(db,session):
    for row in db.scalars(select(Record).where(Record.owner==session.id,Record.kind=='need_change')):
        item=row.payload
        if item.get('field')=='dates' and item.get('trip_id')==session.payload.get('trip_id'):
            yield item


def _retired(db,session):
    """Do not reintroduce a date superseded on one leg via another active leg."""
    for change in _changes(db,session):
        before=change['before']
        current={e['source_id'] for e in change['after']['evidence']}
        for old in before.get('evidence',[]):
            if old['source_id'] not in current:
                yield old['source_id'],old['quote'],(before.get('value') or {}).get('alternatives',[])


def date_update_review(db,session,args,source,old,value):
    if not value:
        return
    prior=old.get('evidence') or []
    if (prior and prior[-1]['source_id']==source.id and old.get('value')!=value
            and args['quote'] not in prior[-1]['quote'] and prior[-1]['quote'] not in args['quote']):
        return dict(status='conflict',reason='separate_timing_clauses',state_changed=False,retryable=True,
                    correction='This topic already records a different clause of this message. Use separate topics for separate legs.')
    for sid,words,options in _retired(db,session):
        if (sid==source.id and (words in args['quote'] or args['quote'] in words)
                and any(a in options for a in value['alternatives'])):
            return dict(status='conflict',reason='superseded_timing_source',state_changed=False,retryable=True,
                        correction='This date was already revised. Use the later guest evidence for this event.')
    # A translated or inherited name is not literal place evidence. Keep the
    # rest of the date and the complete source quote even if the place is open.
    if value.get('place') and value['place'] not in args['quote']:
        value['place']=''


def timing_review(db,session,trip,*,recent=()):
    """Project unresolved date mentions from the original guest event after compression."""
    sources={}
    missing=[]
    uncertain=[]
    deadlines=[]
    grouped={}
    for topic,claim,event,words in _sources(db,session,trip):
        value=claim.get('value')
        if claim['state']=='undecided':
            uncertain.append(dict(topic=topic,source_id=event.id,words=words[:180]))
        if not value:
            continue
        if (value['meaning']=='return' and value['relation']=='not_after' and not value.get('place')):
            deadlines.append(dict(topic=topic,source_id=event.id,words=words[:180],endpoint=None))
        event_data=sources.setdefault(event.id,(event.payload['content'],[]))
        event_data[1].append((words,value['alternatives']))
        if value.get('meaning') in ('arrival','departure','return') and not value.get('place'):
            missing.append(dict(topic=topic,source_id=event.id,words=words[:180]))
        if len(value['alternatives'])==1 and value['meaning'] in ('arrival','departure'):
            o=value['alternatives'][0]
            if o.get('year') and o.get('day'):
                day=date(o['year'],o['month'],o['day']).isoformat()
                grouped.setdefault(day,[]).append(dict(topic=topic,event=value['meaning'],place=value.get('place','')))
    # The first action may be a lookup, before any calendar update. Also
    # include separate bubbles in this guest turn, without creating claims.
    for event in reversed(recent[-40:]):
        if event.owner!=session.id or event.kind!='message' or event.payload.get('role')!='user':
            break
        text=event.payload.get('content')
        if not event.payload.get('guest_image') and isinstance(text,str) and any(
                any(ch.isdigit() for ch in m.group()) for m,_ in _mentions(text)):
            sources.setdefault(event.id,(text,[]))
    if not sources and not uncertain:
        return {}
    for sid,words,options in _retired(db,session):
        if sid in sources:
            sources[sid][1].append((words,options))
    uncovered=[]
    for sid,(text,covered) in sources.items():
        for match,candidates in _mentions(text):
            if any(text.find(words)<=match.start()<text.find(words)+len(words)
                   and any(_same(o,candidates) for o in options) for words,options in covered):
                continue
            left=max(match.start()-60,0)
            for boundary in _BOUNDARY.finditer(text,left,match.start()):
                left=boundary.end()
            right=_BOUNDARY.search(text,match.end())
            excerpt=text[left:min(match.end()+72,right.start() if right else len(text))].strip()
            uncovered.append(dict(source_id=sid,literal=match.group(),words=excerpt))
    transfers={day:legs for day,legs in grouped.items() if len({l['event'] for l in legs})>1}
    review={}
    if uncertain:
        review['undecided_events']=uncertain[:6]
    if deadlines:
        review['return_bounds_only']=deadlines[:6]
    if uncovered:
        review['unassigned_mentions']=uncovered[:8]
    if missing:
        review['place_unrecorded']=missing[:6]
    if transfers:
        review['same_day_events']=transfers
    if recent:
        from beta.travel_calendar import day_count, count_action
        if parts:=day_count(db,session,trip,recent=recent):
            review['day_count']={**parts,'calculate_dates':count_action(parts)}
    if review:
        review['scope']=('Check original clauses. Keep each relevant leg separate, including same-day transfers. '
                         'Use update_trip for a missing event or its stated place. Leaving a place does not establish '
                         'arrival home. These are clues, not a verified connection or a window of tour starts.')
    return review


def _start_periods(db,session,trip,first):
    """Yield only periods traceable to a single current guest constraint."""
    for topic,claim,event,words in _sources(db,session,trip):
        value=claim.get('value')
        if not value or claim['state'] not in ('known','undecided'):
            continue
        dates=value['alternatives']
        month_only=len(dates)==1 and not dates[0].get('day')
        meaning=value.get('meaning')
        if meaning!='local_service' and not (month_only and meaning in ('departure','unspecified')
                                              and not value.get('place')):
            continue
        mentions=list(_mentions(words))
        if len(mentions)!=len(dates) or not all(_same(o,c,literal=True) for o,(_,c) in zip(dates,mentions)):
            continue
        # A second dated leg on the same source prevents using a combined
        # excerpt as the customer's range of possible tour starts.
        if len(dates)>1 and (value['relation']!='window' or
                _BOUNDARY.search(words,mentions[0][0].end(),mentions[-1][0].start())):
            continue
        if value.get('relation') in ('not_before','not_after'):
            continue
        if month_only:
            month=dates[0]['month']
            year=dates[0].get('year') or first.year+(month<first.month)
            if year>9999:
                continue
            low=date(year,month,1)
            high=date(year,month,monthrange(year,month)[1])
            kind='month_filter'
        else:
            if not all(o.get('day') and o.get('year') for o in dates):
                continue
            low,high=(date(o['year'],o['month'],o['day']) for o in (dates[0],dates[-1]))
            kind='local_start_window'
            # A slash-date with two valid readings can anchor a conditional
            # range, but cannot alone confirm a single dated customer fare.
            if (len(dates)==1 and claim['state']=='known' and value['relation']=='alternatives'
                    and len(mentions[0][1])==1):
                kind='local_start'
        yield low,high,dict(kind=kind,topic=topic,source_id=event.id,
                            stated_year=dates[0].get('year'))


def bind_quote_timing(db,session,trip,effective,party_context):
    """Bind only the *effective* lookup. The requested arguments remain in the trace."""
    from beta.business_clock import business_date
    day=effective.get('departure')
    window=effective.get('departure_window')
    if effective.get('query_scope')=='reference' or not (day or window):
        return
    first,last=(date.fromisoformat(day),)*2 if day else (window['start'],window['end'])
    today=business_date()
    if last<today:
        return dict(status='not_applicable',reason='past_departure' if day else 'past_departure_window',offers=[])
    matches=[]
    periods=list(_start_periods(db,session,trip,first))
    for low,high,origin in periods:
        if day and origin['kind']!='local_start':
            continue
        start,end=max(first,low,today),min(last,high)
        if start<=end:
            matches.append((start,end,origin))
    if len(matches)==1:
        start,end,basis=matches[0]
        if not day:
            effective['departure_window']=dict(start=start,end=end)
            basis.update(meaning='Reference starts only. A year not stated by the guest is conditional.',
                         narrowed=first!=start or last!=end)
        party_context['time_basis']=basis
        return
    if day or periods or effective.get('supplements') or effective.get('acknowledgements'):
        return dict(status='insufficient_data',reason='tour_start_not_supported',state_changed=False,
                    retryable=True,correction='Check the latest guest-stated tour start. If none, omit departure '
                    'and departure_window for conditional prices only. A holiday or transfer is not a tour start. '
                    'For a separate comparison outside the current travel period use query_scope=reference. '
                    'Keep that comparison distinct from the guest itinerary.')
    # No supported start. Still allow the advisor to explain conditional
    # tariff bands. Do not filter by the guest's full holiday or transport.
    effective['departure_window']=None
    party_context.update(customer_pricing=False,time_basis=dict(
        kind='open_tariff',meaning='No customer start established. Removed the requested date filter. '
        'These general fare periods do not price the proposed dates or confirm travel feasibility.'))
