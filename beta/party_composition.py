"""Customer-sourced numeric party data; no text or age-based classification."""
from typing import Annotated
from pydantic import BaseModel, ConfigDict, Field, model_validator


class PartyComposition(BaseModel):
    model_config = ConfigDict(extra='forbid')
    adults: int | None = Field(None, ge=0, le=99, strict=True)
    children: int | None = Field(None, ge=0, le=99, strict=True)
    child_ages: list[Annotated[float, Field(strict=True, ge=0, le=120)]] | None = Field(None, description='Known ages in years; partial ages are allowed. Ages do not determine a supplier fare category.')
    room_request: str | None = Field(None, description='Customer request, not confirmed room capacity, availability or a fee exemption.')

    @model_validator(mode='after')
    def coherent(self):
        if self.adults is not None and self.children is not None and not 1 <= self.adults+self.children <= 99:
            raise ValueError('The stated adult and child counts must total 1..99')
        if self.child_ages is not None:
            if self.children is not None and len(self.child_ages)>self.children:
                raise ValueError('More child ages than the recorded child count')
        return self


def merge_party(previous, patch):
    """Patch only supplied components; explicit null clears an unknown value."""
    before=PartyComposition.model_validate(previous or {}).model_dump()
    supplied=PartyComposition.model_validate(patch).model_dump(exclude_unset=True)
    return PartyComposition.model_validate({**before,**supplied}).model_dump()


def bind_quote_party(trip, arguments):
    """Bind arithmetic to recorded known counts; reference queries stay possible."""
    args=dict(arguments)
    if args['query_scope']=='reference':
        return args, {'query_scope':'reference','customer_pricing':False,
            'comparison_to_current_trip':{'state':'unknown','lower_bound':None,'upper_bound':None},
            'meaning':'Arithmetic for an explicitly different party, not this customer fare or a component of it. This comparison establishes neither an upper nor a lower bound for the actual trip; unknown child, room and date pricing cannot be bounded by substituting adults.'}, None
    payload=trip.payload
    composition=payload.get('composition',{})
    party=PartyComposition.model_validate(composition.get('value') or {}) if composition.get('state')=='known' else PartyComposition()
    size=payload.get('party_size',{})
    counts={}
    sources={}
    if size.get('state')=='known' and type(size.get('value')) is int:
        counts['party_size']=size['value'];sources['party_size']=size.get('evidence',[])
    if party.children is not None:
        counts['children']=party.children;sources['children']=composition.get('evidence',[])
    if party.adults is not None and party.children is not None:
        total=party.adults+party.children
        if 'party_size' in counts and counts['party_size']!=total:
            return args,{}, {'status':'invalid_arguments','reason':'recorded_party_counts_conflict',
                'retryable':True,'state_changed':False,
                'correction':'Recorded total and adult/child counts disagree. Reconcile the customer correction with update_trip using its actual source before quoting. Do not ask again for information already supplied.'}
        counts['party_size']=total;sources['party_size']=composition.get('evidence',[])
    bounds=size.get('value') if size.get('state')=='known' and isinstance(size.get('value'),dict) else {}
    total=counts.get('party_size')
    if (total is not None and (
            counts.get('children',0)>total or
            (bounds.get('min') is not None and total<bounds['min']) or
            (bounds.get('max') is not None and total>bounds['max']))):
        return args,{}, {'status':'invalid_arguments','reason':'recorded_party_counts_conflict',
            'retryable':True,'state_changed':False,
            'correction':'Recorded total, bounds or child count disagree. Reconcile the customer evidence with update_trip before quoting.'}
    mismatches=[key for key in ('party_size','children') if args[key] is not None and args[key]!=counts.get(key)]
    if mismatches:
        return args,{}, {'status':'invalid_arguments','reason':'quote_counts_not_bound_to_customer',
            'retryable':True,'state_changed':False,'fields':mismatches,'known_counts':counts,
            'correction':'For current_trip, save explicit customer counts with update_trip first, then omit count arguments or match those records. Omitted known counts are supplied automatically. For an intentionally different example use query_scope=reference and explain its separate conditions; that does not price this party.'}
    args.update(counts)
    if bounds:
        sources['party_bounds']=size.get('evidence',[])
    return args,{'query_scope':'current_trip','customer_pricing':True,'bound_counts':counts,'evidence':sources,
        'party_bounds':bounds or None,
        'unknown_counts':[key for key in ('party_size','children') if key not in counts],
        'meaning':'Numeric inputs come from recorded known customer needs. Unknown counts remain unknown. Customer interpretation is still model work; this binding does not establish fare applicability or booking.'},None
