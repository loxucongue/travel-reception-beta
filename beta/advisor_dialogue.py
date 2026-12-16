"""Choose reference material from verified progress, never classify guest text."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from beta.domain import Evidence
from beta.scoped_rules import permission_denied


class AdvisorExample(BaseModel):
    """Reviewed examples are scoped to one mode. Provenance stays off the wire."""
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    mode: str = Field(min_length=1)
    occasion: Literal['exploring', 'introduced', 'quoted', 'quote_only', 'pricing', 'local', 'scheduled', 'pending']
    market: str = Field('', exclude_if=lambda x: not x)
    product_ids: list[str] = Field(default_factory=list, exclude_if=lambda x: not x)
    # Optional, structured hints from this round only. These fields select
    # teaching material, never a reply or an action on the guest's behalf.
    after_fields: list[str] = Field(default_factory=list, exclude_if=lambda x: not x)
    after_dimensions: list[str] = Field(default_factory=list, exclude_if=lambda x: not x)
    situation: str = Field(min_length=1, max_length=160)
    help: str = Field(min_length=1, max_length=160)
    sample: str = Field(min_length=1, max_length=240)
    contrast: str = Field(min_length=1, max_length=200)
    # Hand-edited service example, not a runtime rewrite of a model answer.
    service_line: str | None = Field(default=None, min_length=1, max_length=160, exclude_if=lambda v: v is None)
    includes_invitation: bool = False
    evidence: list[Evidence] = Field(min_length=1)
    status: Literal['candidate', 'approved'] = 'candidate'

    @model_validator(mode='after')
    def scope(self):
        from beta.domain import TripNeeds
        if set(self.after_fields) - TripNeeds.model_fields.keys() or any(
                not name for name in self.after_dimensions):
            raise ValueError('Invalid example evidence selector')
        if self.after_dimensions and not self.product_ids:
            raise ValueError('Product dimensions require a product scope')
        if self.includes_invitation and (not self.service_line or self.service_line == self.sample):
            raise ValueError('Invitation examples need a distinct channel-neutral service line')
        if self.includes_invitation and self.occasion not in ('introduced', 'quoted', 'quote_only'):
            raise ValueError('Invitation examples require previous delivery')
        if any(e.source_kind != 'operator_review' for e in self.evidence):
            raise ValueError('Use editorial examples, never raw conversation evidence')
        return self


def focus_consultation(data):
    """Carry current guest evidence into the decision, without assigning intent.

    Operates only on the transient model view. The full ledger and exact
    earlier replies remain available. Never make group size a service request.
    """
    focus = data.get('conversation_focus', {})
    guest = focus.get('current_guest')
    if not isinstance(guest, dict):
        return
    trip = data.get('trip', {})
    words = []
    for field in ('interests', 'concerns'):
        for claim in (trip.get(field) or {}).values():
            # A model interpretation or a superseded preference cannot
            # establish what the guest currently wants to discuss.
            if claim.get('state') != 'known':
                continue
            source = next((e for e in reversed(claim.get('evidence', []))
                           if e.get('source_kind') == 'customer_event'
                           and e.get('source_id') and e.get('quote')
                           and len(e['quote']) <= 240), None)
            if source:
                words.append((claim.get('updated_event_revision') or 0, field,
                              source['source_id'], source['quote']))
    if words:
        unique = dict.fromkeys((field, event, quote) for _, field, event, quote
                               in sorted(words, reverse=True))
        guest['guest_priorities'] = [
            dict(field=field, event_id=event, words=quote)
            for field, event, quote in list(unique)[:4]]
    if 'unfinished_help' in data:
        # Offered help in a message and an accepted task are not equivalent.
        guest['work_started_receipts'] = [
            t['task_id'] for t in data['unfinished_help']
            if t.get('status') == 'checking' and t.get('task_id')]
    review = guest.get('review_evidence')
    if review is not None and focus.get('progress', {}).get('trigger') == 'scheduled_review':
        review['room_allocation'] = 'Companions and headcount establish no room request or interest in a supplement.'
        review['scope'] = ('Return to the guest’s own words. Distinguish their interests from topics introduced '
                           'only by the advisor. Consider one new idea in the same direction or wait. '
                           'Silence gives no new consent, reply or progress on an earlier offer.')


def current_package(snapshot, mode, data):
    """A finished, still-applicable single package. Never infer a guest choice."""
    release = data.get('active_release_id')
    product_view = data.get('current_product_evidence', {})
    products = product_view.get('products', [])
    if not release or product_view.get('omitted') or len(products) != 1:
        return None
    product = products[0]
    if (product['kind'] != 'route' or not product.get('available_introductions')
            or not set(product['relationships']).difference(
                {'previous_price_lookup_only_not_selected', 'recorded_recommendation'})):
        return None
    latest = next((r for r in data.get('recorded_introductions', [])
                   if r.get('product_id') == product['id']), None)
    if (not latest or latest.get('complete') is not True or latest.get('release_id') != release
            or latest.get('execution_state') != 'recorded_for_rehearsal'
            or 'read_catalog' not in snapshot['config']['tools']
            or permission_denied(snapshot, 'read_catalog', [product['id']], mode)):
        return None
    for pack in snapshot['catalog'].get('introductions', []):
        if (pack['product_id'] == product['id'] and pack['status'] == 'approved'
                and (not pack.get('service_modes') or mode in pack['service_modes'])
                and pack['id'] == latest.get('package_id') and pack['version'] == latest.get('package_version')
                and len(pack['items']) == latest.get('total_items') == latest.get('next_item_index')):
            return product['id']
    return None


def dialogue_occasion(data, product_id):
    """A lens on prior service, not a next action or a customer intent."""
    focus = data.get('conversation_focus', {})
    event = focus.get('progress', {}).get('trigger')
    if data.get('advisor_collaboration') or data.get('human_control'):
        return None
    if event == 'scheduled_review':
        return 'scheduled'
    if event != 'guest_message' or not focus['progress'].get('inbound_event'):
        return None
    actions = {a['tool'] for a in data.get('current_turn_actions', [])}
    if 'quote' in actions:
        return 'pricing'
    if actions.intersection({'compare_options', 'check_plan', 'revise_plan', 'present',
                             'calculate_dates', 'check_timing'}):
        return None
    guest = focus.get('current_guest', {})
    if 'first_invitation' not in guest.get('contact', {}) or data.get('invitation_history', {}).get('has_older'):
        return 'local'
    if data.get('unfinished_help'):
        return 'pending'
    if product_id:
        shown = guest['delivery']['shown_by_product'][product_id]
        return 'quoted' if shown.get('quote_seen') else 'introduced'
    view = data.get('current_product_evidence', {})
    products = view.get('products', [])
    if not view.get('omitted') and len(products) == 1 and products[0]['kind'] == 'route':
        same = guest.get('delivery', {}).get('shown_by_product', {}).get(products[0]['id'], {})
        if same.get('quote_seen') and not same.get('latest_intro'):
            return 'quote_only'
    if not data.get('recorded_introductions') and not data.get('recent_quote_displays'):
        return 'exploring'
    return None


def practice_example(snapshot, mode, data, methods, product_id, requested):
    """At most one contrasting pair. It cannot activate a method or tool."""
    occasion = dialogue_occasion(data, product_id)
    # Only a successful, current request for the matching skill can expose a
    # demonstration. Prior receipt counts never establish intent or consent.
    view = data.get('current_product_evidence', {})
    products = view.get('products', [])
    route_ids = [p['id'] for p in products]
    if permission_denied(snapshot, 'load_skill', route_ids, mode):
        return
    single = None
    if len(products) == 1 and not view.get('omitted') and products[0]['kind'] == 'route':
        item = products[0]
        if (set(item.get('relationships', [])) - {'recorded_recommendation', 'previous_price_lookup_only_not_selected'}
                and 'read_catalog' in snapshot['config']['tools']
                and not permission_denied(snapshot, 'read_catalog', route_ids, mode)):
            single = item['id']
    fields = {a['arguments'].get('field') for a in data.get('current_turn_actions', [])
              if a['tool']=='update_trip' and a.get('arguments', {}).get('state') in ('known','undecided')}
    reads = data.pop('_example_reads', {}).get(single, ())
    eligible = []
    for example in snapshot['config'].get('advisor_examples', []):
        if (example['mode'] != mode or example['occasion'] != occasion
                or example['status'] != 'approved' and not snapshot['trial_only']
                or example.get('market') and example['market'] != data.get('market')
                or example.get('product_ids') and single not in example['product_ids']):
            continue
        eligible.append(example)
    # A single scoped example replaces the general one. The compiler rejects
    # overlapping ties, so the order of the source files cannot pick a winner.
    for example in sorted(eligible, key=lambda x: (bool(x.get('product_ids')), bool(x.get('market'))),
                          reverse=True):
        skill = ('contact' if example['includes_invitation'] else
                 {'scheduled': 'reengagement', 'pricing': 'pricing'}.get(occasion, 'consultation'))
        scoped = snapshot['config'].get('scoped_methods', {})
        method = next((m for m in methods if m['name'] == skill or
                       scoped.get(m['method_id'], {}).get('replaces_skill') == skill), None)
        if method is None:
            return
        if example['includes_invitation'] and (
                'present' not in snapshot['config']['tools']
                or permission_denied(snapshot, 'present', route_ids, mode)
                or not snapshot['config']['modes'][mode]['proactive_contact']
                or data.get('unfinished_help') or data.get('recorded_contact_invitations')
                or data.get('image_review_pending') or data.get('communication')
                or data.get('contact_review')):
            continue
        if not {skill, method['name'], method['method_id']} & requested:
            # A prior itinerary or quote alone is too weak to make an example
            # about a specific guest question relevant. Fall back to a broader
            # contrast unless a current action supplies the relevant scope.
            if ((example.get('after_fields') or example.get('after_dimensions'))
                    and not fields.intersection(example.get('after_fields', ()))
                    and not set(reads).intersection(example.get('after_dimensions', ()))):
                continue
            # Automatic skills are often never explicitly loaded. Teach the
            # distinction without seeding a channel request or a script to copy.
            method['optional_judgment'] = example['help']
            method['coaching_example'] = {
                'if_relevant': example['situation'],
                'possible_tone': example.get('service_line') or example['sample'],
                'contrast': example['contrast'],
            }
            return
        return {key: example[key] for key in ('situation', 'help', 'sample', 'contrast')}


def service_visuals(snapshot, mode, data, receipts):
    """Attach actual image evidence for a fare discussion, not a compulsory sales step."""
    focus = data.get('conversation_focus', {})
    view = data.get('current_product_evidence', {})
    if (focus.get('progress', {}).get('trigger') != 'guest_message'
            or data.get('human_control') or data.get('advisor_collaboration')
            or not any(a['tool']=='quote' for a in data.get('current_turn_actions', []))
            or not {'present', 'read_catalog'} <= set(snapshot['config']['tools'])
            or view.get('omitted') or len(view.get('products', [])) != 1):
        return
    item, = view['products']
    pid = item['id']
    if (item['kind'] != 'route' or 'inspected_this_turn' not in item['relationships']
            or any(permission_denied(snapshot, name, [pid], mode) for name in ('read_catalog','present'))):
        return
    packs = [p for p in snapshot['catalog'].get('introductions', [])
             if p['product_id']==pid and p['status']=='approved'
             and (not p.get('service_modes') or mode in p['service_modes'])]
    if len(packs) != 1:
        return
    release = data.get('active_release_id')
    if not release or receipts.get('release_id') != release:
        return
    delivered = receipts.get('products', {}).get(pid, {})
    images = {m['id']:m for m in snapshot['catalog']['materials']
              if m['status']=='approved' and m.get('usage_permission', {}).get('state')=='known'
              and m['usage_permission'].get('value') is True}
    seen = {images[mid]['sha256'] for mid in delivered.get('images', []) if mid in images}
    visible = []
    for slot in packs[0]['items']:
        if slot.get('image_role') not in ('vehicle', 'stay') or slot.get('material_by_language'):
            continue
        mid = slot['reference_id']
        if mid in images:
            visible.append({'topic':slot['image_role'], 'material_id':mid,
                            'caption':images[mid]['caption'], 'picture_shown':images[mid]['sha256'] in seen})
    if visible:
        focus['service_pictures'] = {
            'product_id':pid, 'quoted_before':bool(delivered.get('quoted')), 'items':sorted(visible, key=lambda slot:slot['topic']!='vehicle'),
            'scope': ('Actual displays for this product only. Check prior text as well. Pictures illustrate, '
                      'not guaranteed services. If useful show only missing topics with present recommendation '
                      'before giving this turn’s price. Price-only requests need no pictures.')}


def focus_continuation(data, product_id):
    """Keep earlier delivery compact until another product decision is needed.

    The model still sees the whole exchange, scoped boundaries, services to
    re-read and actual receipts. A new lookup, comparison, date, price, plan,
    timer or incomplete delivery keeps the full view. Never touch the ledger.
    """
    def same_discussion(action):
        # Recording who is travelling does not require replaying a complete
        # catalogue. A new route, date, party-size or actual lookup still does.
        return (action['tool'] == 'load_skill' or
                (action['tool'] == 'update_trip' and
                 action.get('arguments', {}).get('field') in
                 {'travel_party', 'decision_participants', 'interests'}))

    if (not product_id or any(not same_discussion(a) for a in data.get('current_turn_actions', []))
            or data.get('method_entity_ids')
            or data.get('advisor_collaboration') or data.get('human_control')
            or data.get('reference_plans') or data.get('timing_scope') or data.get('unfinished_help')):
        return False
    focus = data.get('conversation_focus', {})
    if focus.get('progress', {}).get('trigger') != 'guest_message':
        return False
    view = data['current_product_evidence']
    product, = view['products']
    if product.get('id') != product_id or not product.get('reload'):
        return False
    # Preserve entire restrictions, including transitive fact references.
    facts = product.get('facts', [])
    keep = {f['id'] for f in facts if f['key'] in (
        'service_scope', 'group_terms', 'traveler_eligibility', 'age', 'operating_conditions')}
    if not any(f['key'] == 'service_scope' for f in facts):
        return False
    index = {f['id']: f for f in facts}
    if len(index) != len(facts):
        return False
    pending = list(keep)
    while pending:
        for key in index[pending.pop()].get('qualifying_fact_ids', []):
            if key not in index:
                return False
            if key not in keep:
                pending.append(key)
                keep.add(key)
    short = {k: product[k] for k in (
        'id', 'kind', 'names', 'supplier_id', 'destination_ids', 'source_version',
        'applicable_rules', 'available_dimensions', 'availability', 'relationships', 'reload')
        if k in product}
    short['facts'] = [f for f in facts if f['id'] in keep]
    short['not_loaded'] = sorted(set(product.get('not_loaded', [])) |
                                  {f['key'] for f in facts if f['id'] not in keep} |
                                  {'itinerary', 'materials', 'financial_terms', 'introductions'})
    short['scope'] = ('Earlier delivery, not a guest decision. Use read_catalog for supporting details, '
                      'another package or a requested repeat. Recheck prices via quote.')
    view['products'] = [short]
    retrieved = data.get('retrieved_evidence', {})
    if retrieved.get('release_digest') == view.get('release_digest'):
        for old in retrieved.get('sources', []):
            if not old.get('source_call_id') or old.get('requested_now'):
                continue
            args = old.get('arguments', {})
            if old.get('tool') == 'read_catalog' and args.get('ids') == [product_id]:
                old.pop('result', None)
                old['scope'] = 'Earlier inspection. Reload for its details.'
            elif (old.get('tool') == 'present' and args.get('kind') == 'introduction'
                  and args.get('ids') == [product_id]):
                old.pop('result', None)
                old['scope'] = 'See recorded_introductions for the actual display.'
    return True
