"""Calendar calculations over product records; no intent or availability inference."""
from datetime import date, timedelta
from pydantic import BaseModel, ConfigDict, Field, StrictInt, model_validator
from beta.domain import TravelDateWindow

WEEKDAY_NAMES=('Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday')


class ReferenceCalendarWindow(TravelDateWindow):
    id: str = Field(min_length=1)
    label: str = Field(min_length=1)


class ReferenceDepartureSchedule(BaseModel):
    """Source-backed calendar, deliberately not a confirmed departure/inventory."""
    model_config = ConfigDict(extra='forbid')
    start: date
    end: date
    weekdays: list[StrictInt] | None = Field(None, description='Monday=0; null means not documented, not daily')

    @model_validator(mode='after')
    def valid_calendar(self):
        if self.end < self.start:
            raise ValueError('Reference departure bounds must be ordered')
        if self.weekdays is not None and (not self.weekdays or len(set(self.weekdays)) != len(self.weekdays)
                                         or any(day not in range(7) for day in self.weekdays)):
            raise ValueError('Documented weekdays must be unique integers 0..6; use null if unknown')
        return self


def reference_departures(facts, window, duration=None):
    """Calculate each public record independently; never silently choose a conflict."""
    from beta.domain import TravelDateWindow
    period=TravelDateWindow.model_validate(window)
    records=[]
    for fact in facts:
        spec=ReferenceDepartureSchedule.model_validate(fact['value'])
        dates=[]
        if spec.weekdays is not None:
            start,end=max(period.start,spec.start),min(period.end,spec.end)
            for offset in range(max(0,(end-start).days+1)):
                day=start+timedelta(days=offset)
                if day.weekday() not in spec.weekdays:continue
                item={'date':day.isoformat(),'weekday':day.weekday(),
                      'weekday_name':WEEKDAY_NAMES[day.weekday()]}
                if type(duration) is int and duration>0:
                    try:
                        last_day=day+timedelta(days=duration-1)
                        item['local_itinerary_last_day']=last_day.isoformat()
                        item['local_itinerary_within_query_window']=last_day<=period.end
                        item['days_from_local_end_to_window_end']=(period.end-last_day).days
                    except OverflowError:pass
                dates.append(item)
        records.append({'fact_id':fact['id'],'source_schedule':spec.model_dump(mode='json'),
                        'source_weekday_names':[WEEKDAY_NAMES[n] for n in spec.weekdays] if spec.weekdays is not None else None,
                        'evidence':fact['evidence'],'matching_reference_dates':dates,
                        'calculation_complete':spec.weekdays is not None})
    return {'status':'insufficient_data' if not records or any(not r['calculation_complete'] for r in records)
            else 'conflict' if len(records)>1 else 'success',
            'query_window':period.model_dump(mode='json'),'records':records,
            'weekday_numbering':'Monday=0 through Sunday=6',
            'requires_source_reconciliation':len(records)>1,
            'inventory_confirmed':False,'departure_confirmed':False,
            'not_checked':['transport','personal_leave','flowering','weather','bookings'],
            'meaning':'Calendar matches of recorded reference schedules only, not available or confirmed departures. No matches means no match within these records, not that other arrangements are impossible. Local itinerary end excludes unrecorded transport. The signed days from local end to query-window end are calendar arithmetic, not flight buffers, spare annual leave or confirmation that the whole trip fits. Missing weekday data is unknown, not daily. Multiple records remain separate for source review.'}


def _month_day(value):
    if not isinstance(value,str) or len(value)!=5:
        raise ValueError('Expected MM-DD')
    parsed=date.fromisoformat('2000-'+value)
    return (parsed.month,parsed.day)


def check_operating_date(facts, departure):
    day=date.fromisoformat(departure) if isinstance(departure,str) else departure
    matches=[]; unknown=[]; evidence=[]; checked=[]
    for fact in facts:
        evidence.extend(fact['evidence'])
        value=fact.get('value')
        conditions=value.get('documented_conditions') if isinstance(value,dict) else None
        if not isinstance(conditions,dict):
            unknown.append({'fact_id':fact['id'],'field':'operating_conditions','reason':'missing_or_invalid'})
            continue
        years=conditions.get('years')
        if not isinstance(years,list) or not years or any(type(y) is not int for y in years):
            unknown.append({'fact_id':fact['id'],'field':'years','reason':'missing_or_invalid'})
            continue
        if day.year not in years:
            unknown.append({'fact_id':fact['id'],'field':'years','reason':'outside_documented_years'})
            continue
        for field in ('unavailable_ranges','holiday_ranges','advisor_months'):
            values=conditions.get(field)
            if not isinstance(values,list):
                unknown.append({'fact_id':fact['id'],'field':field,'reason':'missing_or_invalid'})
                continue
            try:
                hits=[]
                for value in values:
                    if field=='advisor_months':
                        if type(value) is not int or not 1<=value<=12:
                            raise ValueError('Invalid month')
                        hit=day.month==value
                    else:
                        if not isinstance(value,list) or len(value)!=2:
                            raise ValueError('Invalid range')
                        start,end=map(_month_day,value); current=(day.month,day.day)
                        hit=start<=current<=end if start<=end else current>=start or current<=end
                    if hit: hits.append(value)
                checked.append({'fact_id':fact['id'],'field':field})
                matches.extend({'fact_id':fact['id'],'field':field,'value':v} for v in hits)
            except (ValueError,TypeError):
                unknown.append({'fact_id':fact['id'],'field':field,'reason':'invalid_condition'})
    if not facts: unknown.append({'field':'operating_conditions','reason':'missing'})
    return {'status':'insufficient_data' if unknown else 'success',
        'departure':day.isoformat(),'matches':matches,'unknown':unknown,'checked':checked,
        'evidence':evidence,'price_confirmed':False,'inventory_confirmed':False,
        'interpretation':'Inclusive product-specific calendar checks, not general public holidays. Matches and unknown fields may coexist. No match means only that the checked restrictions did not match; it does not establish a normal price, sale, stock or booking. quote is required for price eligibility. All source records are retained; conflicting records need clarification.'}
