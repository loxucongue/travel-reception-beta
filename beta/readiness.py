"""Read-only probes over one catalog snapshot. Never record a simulated sale."""
from collections import Counter
from datetime import date
from hashlib import sha256
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from beta.catalog_service import CatalogService
from beta.locale_rendering import extra_pack, fare, message
from beta.locale_resources import BUILTIN, Language, MissingTranslation, available
from beta.reception_entry import entry_fields
from beta.scoped_rules import permission_denied
from beta.source_reply import approved_coverage, coverage_line, simplified


class Probe(BaseModel):
    model_config = ConfigDict(extra='forbid')
    mode: str
    language: Language
    market: str = Field(default='', exclude_if=lambda x:not x)
    as_of: date
    inspect_linked_media: bool = False
    departure: date | None = None
    party: int = Field(default=2, ge=1, le=100)
    children: int = Field(default=0, ge=0, le=100)
    group: Literal['shared','private','custom'] = 'shared'

    @model_validator(mode='after')
    def check(self):
        if self.children > self.party:
            raise ValueError('Children exceed party size')
        if self.departure and self.departure < self.as_of:
            raise ValueError('Departure precedes business day')
        return self


def valid_blob(root, key):
    path = (root / key).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        return False
    digest = sha256()
    try:
        with path.open('rb') as source:
            for block in iter(lambda: source.read(1024 * 1024), b''):
                digest.update(block)
    except OSError:
        return False
    return digest.hexdigest() == key


def quote_preview(result):
    """Fixed-date test only. Retain the QuoteView fields, never raw source or operator data."""
    def keep(row, keys):
        return {k:row[k] for k in keys.split() if k in row}
    view=keep(result,'missing financial_terms_pending')
    view['offers']=[]
    for offer in result.get('offers',[]):
        row=keep(offer,'offer_id reference_only amount total currency unit departure party_size children group_type valid_from valid_until')
        row['eligibility']=keep(offer.get('eligibility') or {},'weekday_names minimum_notice_days excluded_dates')
        view['offers'].append(row)
    view['references']=[keep(r,'offer_id amount currency unit reference_total party_size children validity_state valid_from valid_until months requested_departure description excluded_conditions unconfirmed_conditions')
                        for r in result.get('references',[])]
    view['customer_prerequisites']=[{'token':str(i),'description':p['description']}
                                    for i,p in enumerate(result.get('customer_prerequisites',[]))]
    view['financial_terms']=[keep(t,'id description conditions valid_from valid_until amount currency unit')
                             for t in result.get('financial_terms',[])]
    if result.get('fare_coverage'):
        view['fare_coverage']={}
        for key in ('included','excluded'):
            item=result['fare_coverage'].get(key) or {}
            rows=[]
            for f in item.get('facts',[]):
                # Preserve a gap marker for any item the card would omit.
                if f.get('status')!='approved' or f.get('audience')!='customer' or not isinstance(f.get('value'),str):
                    rows.append({})
                    continue
                rows.append({**keep(f,'status audience value id'),'qualifying_facts':[True] if f.get('qualifying_facts') else []})
            view['fare_coverage'][key]={'state':item.get('state'),'facts':rows}
    return view


def stay_coverage(svc, snapshot, mode, route):
    """Only reference overnight labels from readable modules in a verified day span."""
    duration = route.get('duration_days', {})
    if duration.get('state') == 'known' and duration.get('value') == 1 and len(route['module_ids']) <= 1:
        return {'state':'day_trip'}
    trip = svc.itinerary(route['id'])
    if trip['overnight_sequence'].get('reason') == 'overnight_span_unconfirmed':
        return {'state':'unverified'}
    nights = []
    for day in trip['days'][:-1]:
        claim = day['overnight']
        location = claim.get('value')
        if (claim.get('state') != 'known' or not claim.get('evidence')
                or not isinstance(location, str) or not location.strip()
                or permission_denied(snapshot, 'read_catalog', [day['module_id']], mode)):
            location = None
        nights.append({'night':day['day'], 'location':location})
    missing = sum(not n['location'] for n in nights)
    return {'state':'partial' if missing else 'documented', 'nights':nights, 'missing':missing}


def inspect_catalog(snapshot, probe, blob_root):
    cfg, mode = snapshot['config'], probe.mode
    entry_fields(snapshot,mode,probe.market)
    if probe.language not in (cfg.get('locale_resources') or BUILTIN):
        raise ValueError('Unknown language')
    pack=extra_pack(cfg,probe.language)
    svc = CatalogService(snapshot['catalog'], probe.as_of, mode)
    material_by_id = {m.id:m for m in svc.catalog.materials}
    checked = {}
    def exists(mid):
        key = material_by_id[mid].sha256
        if key not in checked:
            checked[key] = valid_blob(Path(blob_root).resolve(),key)
        return checked[key]

    def display_name(entity):
        names = entity.get('names',{})
        return names.get(probe.language) or next(iter(names.values()),entity['id'])

    rows = []
    for item in svc.catalog.entities:
        if item.kind != 'route':
            continue
        rid = item.id
        def allowed(name):
            return name in cfg['tools'] and not permission_denied(snapshot,name,[rid],mode)
        route = svc.entities.get(rid)
        row = {'id':rid, 'name':item.names.get(probe.language) or next(iter(item.names.values()),rid),
               'status':item.status, 'effect':'unverified'}
        rows.append(row)
        if not route:
            row['unavailable'] = True
            continue
        packages = [x for x in svc.catalog.introductions if x.product_id == rid and x.status=='approved']
        eligible = [x for x in packages if not x.service_modes or mode in x.service_modes]
        edition_allowed = available(cfg,probe.language,mode,probe.market,[rid])
        show = allowed('present') and edition_allowed
        intro = svc.introduce([rid],probe.language) if show else {}
        items = intro.get('items',[])
        shown = {i['material_id'] for i in items if i['kind']=='material'}
        missing = sorted(mid for mid in shown if not exists(mid))
        reason = ('locale_scope' if not edition_allowed else 'disabled' if not show else 'no_package' if not packages
                  else 'scope' if not eligible else 'conflict' if len(eligible)>1
                  else 'translation_missing' if intro.get('reason')=='locale_resource_unavailable'
                  else 'unavailable_item' if intro['status']!='success'
                  else 'missing_blob' if missing else 'available')
        readable = allowed('read_catalog')
        facts = route['facts'] if readable else []
        linked = []
        if show and readable:
            for ref in route['material_references']:
                mid=ref['id']
                checked_here=probe.inspect_linked_media or mid in shown
                linked.append(dict(id=mid,caption=ref['caption'],in_package=mid in shown,
                    image=material_by_id[mid].mime_type in {'image/png','image/jpeg','image/webp','image/gif'},
                    integrity=('valid' if exists(mid) else 'failed') if checked_here else 'unchecked',
                    location=ref['location']['value'] if ref['location']['state']=='known' else None,
                    season=ref['season']['value'] if ref['season']['state']=='known' else None))
        destinations={did:display_name(svc.entities[did]) for did in route['destination_ids']
                      if did in svc.entities and readable and 'read_catalog' in cfg['tools']
                      and not permission_denied(snapshot,'read_catalog',[did],mode)}
        markets=sorted({f['value']['source_market'] for f in facts if f['key']=='product_scope'
                        and isinstance(f['value'],dict) and isinstance(f['value'].get('source_market'),str)})
        keys = Counter(f['key'] for f in facts)
        sale = cfg['modes'][mode]
        coverage = approved_coverage(cfg,mode,route,probe.language) if show and readable else {}
        quote = {}
        if probe.departure and allowed('quote'):
            quote = svc.quote(rid,probe.departure.isoformat(),probe.party,probe.children,probe.group)
        fares = Counter(p.kind for p in svc.catalog.prices if p.id in route['offer_ids']
                        and p.product_id==rid and p.audience=='customer')
        gaps=set(quote.get('missing',[]))
        if not quote.get('offers') and not quote.get('references'):
            gaps.update(reason for entry in quote.get('inapplicable',[]) for reason in entry.get('reasons',[]))
        locale_gaps = ['introduction.'+k for k in intro.get('missing_items',[])] if pack else []
        fee_preview={}
        for key,fact in coverage.items():
            try:
                fee_preview[key]=(message(pack,key,text=fact['value']) if pack else
                                  coverage_line(key,fact,probe.language,simplified(snapshot,mode)))
            except MissingTranslation as exc:
                locale_gaps.append(exc.key)
        preview=None
        if quote and show:
            try:
                preview={'localized_text':fare(pack,quote)} if pack else quote_preview(quote)
            except MissingTranslation as exc:
                locale_gaps.append('quote.'+exc.key)
        invites=sale['proactive_contact'] and show
        if pack and invites and not pack['messages'].get('invite'):
            locale_gaps.append('invite')
            invites=False
        if cfg.get('locale_resources'):
            row.update(locale_allowed=edition_allowed,locale_gaps=locale_gaps)
        row.update(
            presentation_enabled=show,
            fee_preview=fee_preview, quote_preview=preview,
            quote_gaps=sorted(gaps),
            intro=reason, items=items, missing=missing, shown_images=len(shown),
            package_modes=[p.service_modes for p in packages],
            destinations=destinations, source_markets=markets, linked_media=linked,
            summary=route.get('summary','') if readable else '',
            stays=stay_coverage(svc,snapshot,mode,route) if readable else None,
            public_facts=len(facts), topics=sorted(keys), themes=route.get('themes',[]) if readable else [],
            materials=len(route['material_ids']) if show else 0,
            other_materials=len(set(route['material_ids'])-shown) if show else 0,
            coverage=sorted(fee_preview), fees={k:keys[k] for k in ('included','excluded')},
            quote_enabled=allowed('quote'), fares=dict(fares),
            quote_status=quote.get('status'),quote_kind=quote.get('quote_kind'),
            offer_count=len(quote.get('offers',[])), reference_count=len(quote.get('references',[])),
            scheduled=allowed('schedule_followup'), silence=cfg['policy'].get('silence_evaluation_enabled',False),
            invites=invites, handoff=allowed('handoff'),
            read_enabled=allowed('read_catalog'), search_enabled=allowed('search_catalog'))
    return {'rows':rows,'digest':snapshot['digest'],'probe':probe.model_dump(mode='json'),
            'scope':'configuration_only','checked_blobs':len(checked),
            'invalid_blobs':sum(not ok for ok in checked.values())}
