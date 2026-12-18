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
        if not guest['work_started_receipts'] and data['unfinished_help']:
            guest['work_availability']={
                'started':False,'supplier_response':None,
                'scope':'Only local notes and promises. A pending price cannot be described as being checked. '
                        'For status use the task receipt. If conditions changed, the old request needs review.'}
    # Tie the last display to this exchange, not just the route catalogue.
    # A new travel-party claim doesn't say the guest wants to share the file.
    progress = focus.get('progress', {})
    contact = guest.get('contact', {})
    shown = guest.get('delivery', {}).get('shown_by_product', {})
    ledger = data.get('recorded_contact_invitations') or []
    event = progress.get('inbound_event')
    if progress.get('trigger') == 'guest_message' and event and shown:
        claims = [row['field'] for row in guest.get('guest_sources', [])
                  if row.get('state')=='known' and row.get('guest_evidence', {}).get('event_id')==event]
        guest['conversation_receipt'] = {
            'current_event':event, 'facts_added_or_revised':claims,
            'already_introduced':[pid for pid, delivery in shown.items() if delivery.get('full_intro_seen')],
            'unfinished_displays':[pid for pid, delivery in shown.items()
                                   if delivery.get('latest_intro') and not delivery['latest_intro'].get('complete')],
            'already_quoted':[pid for pid, delivery in shown.items() if delivery.get('quote_seen')],
            'no_price_notices':[pid for pid, delivery in shown.items() if delivery.get('unpriced_notice_seen')],
            'previous_question_topics':guest.get('exchange', {}).get('previous_question_topics', []),
            'earlier_invitation':bool(ledger or data.get('invitation_history',{}).get('has_older')),
            'first_invitation_available':'first_invitation' in contact and not ledger
                                        and not data.get('invitation_history',{}).get('has_older'),
            'scope':'Past actions only. Use the latest customer message for new needs, never infer them from the receipt.'}
        receipt = guest['conversation_receipt']
        # Keep the two sides of the exchange separate. Match only recorded
        # subjects, never infer from a substring that the guest has no question.
        receipt['answered_topics'] = sorted(set(claims).intersection(receipt['previous_question_topics']))
        receipt['other_recorded_topics'] = sorted(set(claims).difference(receipt['answered_topics']))
    review = guest.get('review_evidence')
    if review is not None and focus.get('progress', {}).get('trigger') == 'scheduled_review':
        if ledger:
            review['recent_invitation'] = {
                'revision':ledger[0].get('source_revision'),
                'scope':'An offer is already open. A repeat of its explanation or another way to ask is not new help.'}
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


def sourced_progress(trip, guest_messages):
    """Link current claims only to guest words still available in this exchange.

    Keys are existing event IDs. These are the advisor's recorded subjects,
    not new facts, inferred intent, or permission to initiate contact.
    """
    result = {}
    for key in ('travel_party', 'party_size', 'decision_participants', 'current_priority',
                'interests', 'concerns', 'budget', 'accessibility', 'duration', 'dates',
                'origin', 'destination', 'selected_route', 'service_mode', 'composition'):
        value = trip.get(key) or {}
        claims = value.values() if key in ('dates', 'interests', 'concerns') else (value,)
        for claim in claims:
            if claim.get('state') != 'known':
                continue
            source = next((e for e in reversed(claim.get('evidence', []))
                           if e.get('source_kind') == 'customer_event'), None)
            if not source:
                continue
            event, quote = source.get('source_id'), source.get('quote') or ''
            if event in guest_messages and quote.strip() and quote in guest_messages[event]:
                result.setdefault(event, set()).add(key)
    return {key: sorted(fields) for key, fields in result.items()}


def _current_subjects(data, guest):
    """Resolve one active guest contribution, including consecutive bubbles."""
    focus = data.get('conversation_focus', {})
    progress = focus.get('progress', {})
    latest = progress.get('inbound_event')
    texts = focus.get('customer_statements_newest_first', [])
    if (progress.get('trigger') != 'guest_message' or not latest or not texts
            or texts[0].get('event_id') != latest):
        return {}
    events = {latest, *progress.get('inbound_group', [])}
    sources = sourced_progress(data.get('trip', {}), {
        m['event_id']: m['content'] for m in texts if m.get('event_id') in events})
    if sources:
        guest.setdefault('exchange', {})['current_topics_by_guest_event'] = sources
    return sources


def practice_example(snapshot, mode, data, methods, product_id, requested):
    """At most one contrasting pair. It cannot activate a method or tool."""
    occasion = dialogue_occasion(data, product_id)
    # Only a successful, current skill request can expose a full demonstration.
    # Prior receipt counts never establish intent or consent.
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
    focus = data.get('conversation_focus', {})
    guest = focus.get('current_guest', {})
    cfg = snapshot['config']
    guided = (cfg.get('delivery_choices') or {}).get('guided_delivery', False)
    if guided:
        current = _current_subjects(data, guest)
        fields = {field for topics in current.values() for field in topics}
        # A prior introduction is context for the new question, not a sales
        # cue. Keep the original delivery receipts, without a second pitch.
        if 'consultation_progress' in guest and focus.get('progress', {}).get('trigger') == 'guest_message':
            guest['consultation_progress'].pop('use', None)
    reads = data.pop('_example_reads', {}).get(single, ())
    def choices(stage):
        eligible=[]
        for example in snapshot['config'].get('advisor_examples', []):
            if (example['mode'] != mode or example['occasion'] != stage
                    or example['status'] != 'approved' and not snapshot['trial_only']
                    or example.get('market') and example['market'] != data.get('market')
                    or example.get('product_ids') and single not in example['product_ids']):
                continue
            if ((example.get('after_fields') or example.get('after_dimensions'))
                    and not fields.intersection(example.get('after_fields', ()))
                    and not set(reads).intersection(example.get('after_dimensions', ()))):
                continue
            eligible.append(example)
        return sorted(eligible, key=lambda x: (bool(x.get('product_ids')), bool(x.get('market'))),
                      reverse=True)

    # A pending verification and delivered material can coexist. Keep work
    # status as the primary lesson. A verified offer illustrates what the
    # advisor could do with already delivered material, not a new action.
    receipt=guest.get('delivery',{}).get('shown_by_product',{}).get(product_id,{})
    if (not guided and snapshot['config'].get('delivery_choices') and occasion in ('pending','quoted')
            and product_id and single==product_id and receipt.get('full_intro_seen')
            and receipt.get('quote_seen') and 'first_invitation' in guest.get('contact',{})
            and not any(data.get(k) for k in ('communication','image_review_pending','contact_review',
                'recorded_contact_invitations','_invitation_permission'))
            and 'present' in snapshot['config']['tools']
            and any(m['name']=='contact' for m in methods)
            and snapshot['config']['modes'][mode]['proactive_contact']
            and not permission_denied(snapshot,'present',[single],mode)):
        offer=next(iter(choices('quoted')),None)
        if offer and offer['includes_invitation'] and offer.get('service_line'):
            guest['share_help_if_relevant']={
                'only_if':offer['situation'],'example_offer':offer['service_line'],
                'judgment':offer['help'],'otherwise':offer['contrast'],
                'scope':'A possible convenience for discussion. No new fact, consent or work status. '
                        'If relevant, offer the help and consider one invitation in the same message. '
                        'Let them decide before writing a handout.'}
    candidates = choices(occasion)
    scoped = cfg.get('scoped_methods', {})
    contact_requested = any(name == 'contact' or scoped.get(name, {}).get('replaces_skill') == 'contact'
                            for name in requested)
    if guided and occasion == 'pending' and product_id and receipt.get('full_intro_seen'):
        # Keep the pending task. They can still ask for an example of how to
        # share already-delivered material, never a claim of completed work.
        if contact_requested or 'decision_participants' in fields:
            candidates = choices('quoted' if receipt.get('quote_seen') else 'introduced') + candidates
    if guided and contact_requested:
        # A successful on-demand read takes precedence over an incidental
        # demonstration selected by a catalog read in the same turn.
        candidates.sort(key=lambda e: not e['includes_invitation'])
    for example in candidates:
        skill = ('contact' if example['includes_invitation'] else
                 {'scheduled': 'reengagement', 'pricing': 'pricing'}.get(occasion, 'consultation'))
        method = next((m for m in methods if m['name'] == skill or
                       scoped.get(m['method_id'], {}).get('replaces_skill') == skill), None)
        if guided and method is None:
            continue
        if method is None:
            return
        explicit = bool({skill, method['name'], method['method_id']} & requested)
        if guided:
            if example['includes_invitation']:
                # A method read is not evidence that companions are discussing
                # a decision. The method and permission remain available.
                if fields and fields <= {'travel_party','party_size','composition'}:
                    continue
                from beta.advisor_delivery import contact_choices
                # This controls teaching material only. The invitation tool
                # remains available without logging a decision or reading a skill.
                if (not single or 'first_invitation' not in guest.get('contact', {})
                        or not contact_choices(cfg, mode, data, data.get('_invitation_permission'))
                        or 'present' not in cfg['tools'] or permission_denied(snapshot,'present',route_ids,mode)
                        or data.get('contact_review') or data.get('image_review_pending')
                        or not (explicit or 'decision_participants' in fields
                                or fields.intersection(example.get('after_fields', ())))):
                    continue
            if explicit:
                return {key: example[key] for key in ('situation','help','sample','contrast')}
            # Avoid a fabricated scene for a timer, a pause or a new guest.
            # The base methods are active regardless of these optional examples.
            if not (example['includes_invitation'] or example.get('after_fields')
                    or example.get('after_dimensions')):
                continue
            method['field_practice'] = {
                'hypothetical_only': example['situation'], 'judgment': example['help'],
                'contrast': example['contrast'], 'tone_if_relevant': example.get('service_line') or example['sample']}
            return
        if example['includes_invitation'] and (
                'present' not in snapshot['config']['tools']
                or permission_denied(snapshot, 'present', route_ids, mode)
                or not snapshot['config']['modes'][mode]['proactive_contact']
                or data.get('unfinished_help') or data.get('recorded_contact_invitations')
                or data.get('image_review_pending') or data.get('communication')
                or data.get('contact_review') or data.get('_invitation_permission')):
            continue
        if not explicit:
            # Automatic skills are often never explicitly loaded. Teach the
            # distinction without seeding a channel request or a script to copy.
            method['optional_judgment'] = example['help']
            if occasion == 'scheduled':
                # Never pass the guest in the example off as the current one.
                # Schedule eligibility and having received a route do not
                # evidence an interest in a specific attraction.
                guest = data.get('conversation_focus', {}).get('current_guest', {})
                method['example_scope'] = {
                    'evidenced_interest_or_concern_events':list(dict.fromkeys(
                        row['event_id'] for row in guest.get('guest_priorities', []))),
                    'scope':'The scenario below belongs to someone else. Use an interest only from actual '
                            'guest words. Without one, a new visual can stand alone, or wait.'}
            method['coaching_example'] = {
                'if_relevant': example['situation'],
                'possible_tone': example.get('service_line') or example['sample'],
                'contrast': example['contrast'],
            }
            return
        return {key: example[key] for key in ('situation', 'help', 'sample', 'contrast')}


def next_exchange(data, product_id, focused, *, trim_repeated_limits=False):
    """Summarise the exchange *after* committing this turn's guest corrections.

    Use completed service and actual replies, not inferred intent. A fact about
    companions or dates is not an instruction to advertise another product. No
    tool is executed or preselected by this context projection.
    """
    focus = data.get('conversation_focus', {})
    guest = focus.get('current_guest', {})
    receipt = guest.get('conversation_receipt', {})
    if (not product_id or product_id not in receipt.get('already_introduced', ())
            or data.get('human_control') or data.get('advisor_collaboration')):
        return
    if product_id in receipt.get('unfinished_displays', ()):
        return
    # One record for the last exchange. Put the client and what has already
    # been done next to each other at the decision, without repeating the pitch.
    event = receipt['current_event']
    if not any(e.get('event_id') == event for e in focus.get('customer_statements_newest_first', [])):
        return
    response = {
        'guest_event':event, 'product_id':product_id,
        'introduction':'complete', 'price_card_shown':product_id in receipt['already_quoted'],
        'answered_my_question':receipt.get('answered_topics', []),
        'new_details':receipt.get('other_recorded_topics', []),
        'first_offer_available':receipt['first_invitation_available'],
        'recipient':'The person writing here. They can share with their party. A companion is not a contact lead.',
        'scope':'The guest has the introduction. If their message just answers you, thank them and let them look. '
                'For a new question, answer the question. For a decision with companions, consider saving them work. '
                'Do not create a new question or describe the trip again to fill a pause.'}
    if 'work_started_receipts' in guest:
        response['started_tasks'] = guest['work_started_receipts']
    focus['next_exchange'] = response
    # Having dates or a plan on record keeps the evidence expanded, but it
    # must not erase our progress when the guest comes back to discuss it.
    if not (focused or trim_repeated_limits):
        return
    # Product limits are also stored as full scoped facts. Keep the one complete
    # version in view. Do not repeat long itineraries at the end of a chat turn.
    products = data['current_product_evidence']['products']
    facts = {f['id']: f.get('value') for f in products[0].get('facts', [])}
    for row in focus.get('product_limits_for_reply', []):
        keys = row.get('fact_ids', [])
        if (keys and row.get('product_id') == product_id and row.get('conditions')
                and all(k in facts for k in keys)
                and row['conditions'] == [facts[k] for k in keys]):
            del row['conditions']
            row['see_full_conditions'] = 'Use the indicated scoped facts for any service claim.'


def decision_options(data, methods):
    """Surface a useful optional action next to the verified combined delivery.

    Only a contact method with an eligible, automatically loaded example
    supplies the style. This is neither permission nor a classification.
    Cross-product, open work, consent changes and inactive methods never
    borrow an invitation. Only the model can decide to actually invite.
    """
    focus=data.get('conversation_focus', {})
    exchange=focus.get('next_exchange') or {}
    if (not exchange.get('first_offer_available') or not exchange.get('price_card_shown')
            or focus.get('progress',{}).get('trigger')!='guest_message'
            or data.get('unfinished_help') or data.get('contact_review')
            or data.get('image_review_pending') or data.get('communication')
            or data.get('method_entity_ids') or data.get('reference_plans')
            or data.get('current_turn_actions')):
        return
    example=next((m.get('coaching_example') for m in methods if m['name']=='contact'),None)
    if example:
        exchange['if_the_guest_is_taking_the_material_to_others']={
            'already_shown':['introduction','price_card'],
            'available_action':{'tool':'present','kind':'contact_invitation'},
            'why':example['possible_tone'],
            'choice':'If they need to discuss it, make forwarding easier for this guest. '
                     'Offer the material to them here or ask once for their own preferred channel. '
                     'For a question, a companion detail or a preference to stay here, help here.'}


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


def focus_continuation(data, product_id, *, preserve_nights=False):
    """Keep earlier delivery compact until another product decision is needed.

    The model still sees the whole exchange, scoped boundaries, services to
    re-read and actual receipts. A new lookup, comparison, date, price, plan,
    timer or incomplete delivery keeps the full view. Never touch the ledger.
    """
    def same_discussion(action):
        # Recording who is travelling does not require replaying a complete
        # catalogue. Current price and date actions still reopen the full view.
        return (action['tool'] == 'load_skill' or
                (action['tool'] == 'update_trip' and
                 action.get('arguments', {}).get('field') in
                 {'party_size', 'travel_party', 'decision_participants', 'interests'}))

    if (not product_id or any(not same_discussion(a) for a in data.get('current_turn_actions', []))
            or data.get('method_entity_ids')
            or data.get('advisor_collaboration') or data.get('human_control')
            or data.get('reference_plans') or data.get('timing_scope')):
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
    if preserve_nights and product.get('overnight_sequence'):
        short['overnight_sequence']=product['overnight_sequence']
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


def past_lookup_index(data):
    """Drop obsolete query hypotheses from the wire, preserving ways back.

    All selection and policy checks have already run. Source IDs, inspected
    topics and gap indicators let the agent reopen the detailed record.
    The full evidence with the original query stays in the execution log.
    """
    ev = data.get('retrieved_evidence') or {}
    prior = ev.get('omitted_reload_if_needed') or []
    if not prior:
        return
    projected = []
    for row in prior:
        tool = row.get('tool')
        if (tool not in ('read_catalog', 'search_catalog', 'quote', 'compare_options')
                or row.get('requested_now') or not row.get('source_call_id')):
            projected.append(row)
            continue
        args = row.get('arguments') or {}
        entry = {k:row[k] for k in ('tool','source_call_id','prior_catalogue_gap','directory_incomplete') if k in row}
        entry['arguments'] = {k:args[k] for k in ('ids','product_id','destination_ids','kinds','dimensions') if k in args}
        if row.get('previously_read_objects'):
            entry['previously_read_objects'] = [
                {k:item[k] for k in ('id','kind','names','available_dimensions','materials') if k in item}
                for item in row['previously_read_objects']]
        projected.append(entry)
    ev['omitted_reload_if_needed'] = projected
    ev['omitted_scope'] = ('Earlier lookups only. Reopen IDs with read_catalog or search again. '
                           'For a price use quote with current guest conditions. A lookup cannot '
                           'supply a guest need, current facts or evidence of delivery.')
