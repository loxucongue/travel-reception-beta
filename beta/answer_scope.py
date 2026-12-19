"""Bind a visible card to a decision, never to an inferred guest intent."""


from typing import Literal

from beta.catalog_actions import Arguments, Wait


class SocialChoice(Arguments):
    choice: str
    locale: Literal['zh_hant','zh_hans','en']


class ClosingWait(Wait):
    acknowledgement: SocialChoice | None = None


def guest_turn(config, *, scheduled, advisor):
    return bool((config.get('delivery_choices') or {}).get('advisor_decision')
                and not scheduled and not advisor)


def needs_fare_choice(focus, evidence):
    # A burst may be one fragmented question. A lookup may be only for the
    # fare. Neither establishes a second intent. Ask who owns completion.
    progress = focus.get('progress', {})
    return bool(len(progress.get('inbound_group', [])) > 1 or
                (evidence and (evidence.opened or evidence.finished['search_catalog'])))


def offer(menu, *, check_fare, closings=None):
    """Change only this turn's fresh guided menu, never release contracts."""
    for item in menu:
        fn = item['function']
        schema = fn['parameters']
        props = schema['properties']
        if fn['name']=='wait' and closings and 'acknowledgement' in props:
            schema = ClosingWait.model_json_schema()
            schema['$defs']['SocialChoice']['properties']['choice']['enum'] = list(closings)
            schema['properties']['acknowledgement']['description'] = (
                'Optional social reaction only. For your own wording or facts use consult_guest or present. '
                'For silence omit this field. ' + ' / '.join(f"{k} → {v['en']}" for k,v in closings.items()))
            fn['parameters']=schema
        if fn['name'] == 'show_detail' and 'more_questions' in props:
            schema['required'].append('more_questions')
            fn['description'] = (
                'Show a requested section or a useful new picture with its own caption. '
                'Choose more_questions=false only when the caption alone serves the guest. '
                'For a decision, discussion or another answer still to address choose true, '
                'or just use consult_guest without a picture. share_overview has no price. '
                'For the entire route use show_introduction.')
        if fn['name'] == 'present' and check_fare and 'quote_source_id' in props:
            props['fare_covers_turn'] = {
                'type':'boolean','enum':[True],
                'description':'Required only for kind=reply with quote_source_id. True means the fare '
                              'and selected fields answer every current guest need.'}
            fn['description'] = fn['description'].replace('comparison_to_present','fare_delivery').replace(
                'The single fare_gap_reply','The complete fare reply')
            fn['description'] += (
                ' Confirm fare_covers_turn=true for a complete fare reply. To also answer a separate '
                'question use consult_guest with quote_source_id when offered, or kind=quote then answer.')


def decode(fn, raw):
    """The choice is wire metadata. Never silently convert a closing reply into a display."""
    if not isinstance(raw,dict):
        return raw, None
    schema = fn['parameters']
    if (fn['name']=='show_detail' and 'more_questions' in schema['required']
            and type(raw.get('more_questions')) is not bool):
        reason = 'choose_detail_completion'
        correction = ('Nothing shown. Does this caption fully help the guest? Choose more_questions=false '
                      'if so, true if adding advice, or choose a direct reply without a photo.')
    elif fn['name']=='present' and ('fare_covers_turn' in raw or (
            raw.get('kind')=='reply' and raw.get('quote_source_id') and
            'fare_covers_turn' in schema['properties'])):
        if ('fare_covers_turn' in schema['properties'] and raw.get('kind')=='reply'
                and raw.get('quote_source_id') and raw.get('fare_covers_turn') is True):
            return {k:v for k,v in raw.items() if k!='fare_covers_turn'}, None
        reason = 'choose_fare_completion'
        correction = ('Nothing shown. Review all current messages. Use consult_guest with quote_source_id '
                      'for a separate answer if offered, kind=quote to continue, or fare_covers_turn=true '
                      'only on a complete kind=reply with the price.')
    else:
        return raw, None
    return None, dict(status='invalid_arguments', reason=reason, state_changed=False, displayed=False,
                      retryable=True, correction=correction)


def options(quoted, menu, focus):
    """Use one scoped set of IDs for all options. No generated prices or customer data here."""
    refs = {key:quoted[key] for key in ('ids','quote_source_id')}
    progress = focus.get('progress', {})
    choices = {'current_guest_events':list(reversed(progress.get('inbound_group') or
                                                   [progress.get('inbound_event')]))}
    if any(t['function']['name']=='consult_guest' and
           'quote_source_id' in t['function']['parameters']['properties'] for t in menu):
        choices['fare_and_separate_answer'] = dict(
            tool='consult_guest', **refs,
            add='customer_message addressing the other need and display_language. Leave amounts to the card. '
                'Use verified facts or explain what is unknown. No invitation with this card.')
    choices['fare_then_continue'] = dict(tool='present', kind='quote', **refs)
    choices['complete_fare_reply'] = dict(tool='present', kind='reply', **refs, fare_covers_turn=True)
    return choices


def fare_view(view, menu, focus):
    quote = view.get('presentation_arguments') or view.get('gap_reply')
    if not quote:
        return view
    # Retain prices, previews and conditions. Replace the terminal default
    # only in the provider view, after the executor recorded its evidence.
    result = {k:v for k,v in view.items() if k not in ('presentation_arguments','gap_reply','gap_scope')}
    consultation = {k:v for k,v in view.get('current_consultation',{}).items() if k!='mixed_question_option'}
    consultation['fare_delivery'] = options(quote,menu,focus)
    if view.get('quote_kind')=='unpriced':
        consultation['fare_limit']='No confirmed fare. No work started. Omit follow_up and asked_for on the gap.'
    return {**result,'current_consultation':consultation}
