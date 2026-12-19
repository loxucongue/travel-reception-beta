"""Compare nested calendar spans without inferring travel, service or booked time."""
from datetime import date
from itertools import product
import re

from sqlalchemy import select

from beta.db import Record
from beta.timing_evidence import _DATES, _mentions, _same, _sources


def _guest(session,row):
    return (row.owner==session.id and row.kind=='message' and row.payload.get('role')=='user'
            and not row.payload.get('guest_image') and isinstance(row.payload.get('content'),str))


def _literal_days(rows):
    # A truncated slash-year, impossible date or month alone can change
    # which two dates are meant. Do not silently skip it to form a pair.
    hits=[]
    for event in rows:
        text=event.payload['content']
        mentions=list(_mentions(text))
        if len(mentions)!=sum(1 for _ in _DATES.finditer(text)):
            return []
        for match,readings in mentions:
            if not any(day for _,_,day in readings):
                if any(c.isdigit() for c in match.group()):
                    return []
                continue
            if (re.match(r'/\d',text[match.end():]) or re.search(r'\d/$',text[:match.start()])
                    or any(y==0 for y,_,_ in readings)):
                return []
            hits.append((event.id,readings))
    return hits


def _readings(candidates,years):
    for year,month,day in candidates:
        for y in ([year] if year else years):
            try:
                yield date(y,month,day)
            except ValueError:  # e.g. Feb 29 in a non-leap calendar year
                continue


def _recorded(db,session,trip):
    # Compare calendar anchors, not estimates of available days. Neither
    # a flexible month nor an unrelated arrival is an outbound anchor.
    anchors={}
    for _,claim,event,words in _sources(db,session,trip):
        value=claim.get('value') or {}
        role=value.get('meaning')
        if role not in ('departure','return'):
            continue
        if (role in anchors or claim['state']!='known' or len(value['alternatives'])!=1 or
                (role=='return' and value['relation']!='not_after') or
                (role=='departure' and value['relation'] not in ('alternatives','approximate'))):
            return
        option=value['alternatives'][0]
        if not option.get('year') or not option.get('day') or not any(
                _same(option,readings) for _,readings in _mentions(words)):
            return
        anchors[role]=(date(option['year'],option['month'],option['day']),event.id)
    if len(anchors)==2:
        (first,a),(last,b)=anchors['departure'],anchors['return']
        if 1 < (last-first).days <= 365:
            return first,last,[a,b]


def _adjacent_pair(session,history):
    earlier=[]
    for row in reversed(history):
        if _guest(session,row):
            earlier.append(row)
        elif earlier or row.owner!=session.id or row.payload.get('role')!='assistant':
            break
    return _literal_days(reversed(earlier))


def _years(session,history):
    # A year proposed by the model alone is insufficient. A year not
    # given with an anchor is usable only for a conditional calculation
    # and only when there is one possible guest year in the recent context.
    return {y:row.id for row in history if _guest(session,row)
            for _,values in _mentions(row.payload['content']) for y,_,day in values if y and day}


def day_count(db,session,trip,*,recent):
    """Compare nested dates without deciding what the guest meant by a leg.

    Accept a fresh triple, or a fresh pair sharing the previous turn's
    first day. In particular, a lone replacement date is not evidence of
    a third day between two old anchors, even if it falls inside the span.
    """
    if trip.id!=session.payload.get('trip_id') or trip.kind!='trip':
        return
    history=recent[-40:]
    latest=[]
    for row in reversed(history):
        if not _guest(session,row):
            break
        latest.append(row)
    spoken=_literal_days(reversed(latest))
    if len(spoken) not in (2,3):
        return
    previous=[] if len(spoken)==3 else _adjacent_pair(session,history[:-len(latest)])
    if len(spoken)==2 and len(previous)!=2:
        return
    literals=previous+spoken
    years={y for _,values in literals for y,_,_ in values if y}
    year_sources={}
    bounds=previous or (spoken[0],spoken[-1])
    if any(y is None for _,values in bounds for y,_,_ in values):
        year_sources=_years(session,history)
        years=set(year_sources)
        if len(years)!=1:
            return
    if len(years)>2:
        return
    # Respect the relationship in the guest's own dates before accepting
    # the model's recorded dates. Do not let a guess break locale ties.
    possible=set()
    for days in product(*(_readings(values,years) for _,values in literals)):
        if previous:
            first,last,repeated,middle=days
            if first!=repeated:
                continue
        else:
            first,middle,last=days
        if first<middle<last and (last-first).days<=365:
            possible.add((first,middle,last))
    if len(possible)!=1:
        return
    start,middle,end=possible.pop()
    ids=[sid for sid,_ in literals]
    if trip.payload.get('dates'):
        anchors=_recorded(db,session,trip)
        if not anchors or (start,end)!=anchors[:2]:
            return
        ids+=anchors[2]
        basis='outbound_to_return_limit'
    elif previous:
        basis='guest_date_pairs_only'
    else:
        return
    # Half-open head [start,middle) + inclusive tail [middle,end]. Never
    # debit the first leg again. This does not compute hours or ride time.
    return dict(basis=basis,guest_event_ids=list(dict.fromkeys(ids)),first=start.isoformat(),
                split=middle.isoformat(),last=end.isoformat(),context_year_sources=list(year_sources.values()),
                inclusive_total=(end-start).days+1,excluded_before_split=(middle-start).days,
                inclusive_from_split=(end-middle).days+1,
                scope='Conditional date count only. Earlier days are already excluded. The split is not '
                      'confirmed day one. Neither interval establishes sightseeing days, the return leg, '
                      'a deadline location or feasibility. Do not mirror outbound transport onto the return.')


def count_action(parts):
    return {'start':parts['split'],'end':parts['last']}


def date_count_option(db,session,trip,result,*,recent=None,allow_endpoint=False):
    """Recheck a recorded calculation before projecting or rendering the count."""
    if result.get('operation') not in ('local_itinerary','difference') or result.get('status')!='success':
        return
    if recent is None:
        recent=list(reversed(db.scalars(select(Record).where(Record.kind=='message',Record.owner==session.id)
                    .order_by(Record.created_at.desc(),Record.id.desc()).limit(40)).all()))
    parts=day_count(db,session,trip,recent=recent)
    if not parts or result.get('start')!=parts['split']:
        return
    if result['operation']=='local_itinerary':
        return dict(parts=parts,calculate_dates=count_action(parts),
                    use='For a date-count question, calculate this difference instead. It requires no '
                        'tour start and does not set the length of the local product.')
    if (result.get('end')==parts['last'] and result.get('calendar_record_id')
            and result.get('inclusive_calendar_days')==parts['inclusive_from_split']):
        option=dict(parts=parts,presentation=dict(kind='reply',calendar_source_id=result['calendar_record_id']),
                    use='For calendar arithmetic. Use the guest language. No added advice or invitation.')
        if (allow_endpoint and parts['basis']=='outbound_to_return_limit'
                and any(event.id in parts['guest_event_ids'] and
                        (value:=claim.get('value')) and value['meaning']=='return'
                        and not value.get('place') for _,claim,event,_ in _sources(db,session,trip))):
            option['optional_question']={'asked_for':['return_endpoint'],
                                         'when':'Only if the deadline location still matters and has not been answered.'}
        return option


def count_text(parts,en,hans):
    first,split,last=[date.fromisoformat(parts[k]) for k in ('first','split','last')]
    total=parts['inclusive_total']
    count=parts['inclusive_from_split']
    if en:
        return (f'Counting both dates, {first} to {last} is {total} calendar days. '
                f'If you count from {split}, it’s {count} days, with the earlier stretch already excluded. '
                'How much of that time you can spend sightseeing depends on your arrival and return arrangements.')
    def label(d):
        return f'{d.year}年{d.month}月{d.day}日' if first.year!=last.year else f'{d.month}月{d.day}日'
    a,b,c=map(label,(first,split,last))
    if hans:
        return (f'从{a}算到{c}，含首尾一共{total}天。如果从{b}算起，刚好是{count}天，前面那段已经没算进去了～'
                '实际能玩几天，还要看抵达和回程的安排。')
    return (f'從{a}算到{c}，含頭尾一共{total}天。如果從{b}算起，剛好是{count}天，前面那段已經沒算進去了～'
            '實際能玩幾天，還要看抵達和回程的安排。')
