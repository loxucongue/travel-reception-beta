"""Choose reference material from verified progress, never classify guest text."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from beta.domain import Evidence
from beta.scoped_rules import permission_denied


class AdvisorExample(BaseModel):
    """Reviewed examples are scoped to one mode. Provenance stays off the wire."""
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    mode: str = Field(min_length=1)
    occasion: Literal['exploring', 'introduced', 'quoted', 'quote_only', 'pricing', 'local', 'scheduled']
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
        if self.includes_invitation and (not self.service_line or self.service_line == self.sample):
            raise ValueError('Invitation examples need a distinct channel-neutral service line')
        if self.includes_invitation and self.occasion not in ('introduced', 'quoted', 'quote_only'):
            raise ValueError('Invitation examples require previous delivery')
        if any(e.source_kind != 'operator_review' for e in self.evidence):
            raise ValueError('Use editorial examples, never raw conversation evidence')
        return self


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
    for example in snapshot['config'].get('advisor_examples', []):
        if (example['mode'] != mode or example['occasion'] != occasion
                or example['status'] != 'approved' and not snapshot['trial_only']):
            continue
        skill = ('contact' if example['includes_invitation'] else
                 {'scheduled': 'reengagement', 'pricing': 'pricing'}.get(occasion, 'consultation'))
        scoped = snapshot['config'].get('scoped_methods', {})
        method = next((m for m in methods if m['name'] == skill or
                       scoped.get(m['method_id'], {}).get('replaces_skill') == skill), None)
        if method is None:
            return
        route_ids = [p['id'] for p in data.get('current_product_evidence', {}).get('products', [])]
        if permission_denied(snapshot, 'load_skill', route_ids, mode):
            return
        if example['includes_invitation'] and (
                'present' not in snapshot['config']['tools']
                or permission_denied(snapshot, 'present', route_ids, mode)
                or not snapshot['config']['modes'][mode]['proactive_contact']
                or data.get('unfinished_help') or data.get('recorded_contact_invitations')
                or data.get('image_review_pending') or data.get('communication')
                or data.get('contact_review')):
            return
        if not {skill, method['name'], method['method_id']} & requested:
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


def focus_continuation(data, product_id):
    """Use the completed introduction as context only for the next opening read.

    The model still sees the whole exchange, scoped boundaries, services to
    re-read and actual receipts. A new lookup, comparison, date, price, plan,
    timer or incomplete delivery keeps the full view. Never touch the ledger.
    """
    if (not product_id or any(action['tool'] != 'load_skill' for action in data.get('current_turn_actions', []))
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
