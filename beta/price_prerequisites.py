"""Validate provenance, not the meaning of a customer's acknowledgement."""
import hashlib
import json
from beta.catalog import Catalog
from beta.db import Record


def prerequisite_token(price, requirement):
    # Any fare/product/condition change requires a new argument token.
    content={'price':price.model_dump(mode='json'),'requirement_id':requirement.id}
    return hashlib.sha256(json.dumps(content,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def prerequisite_view(price, requirement):
    return {'offer_id':price.id,'product_id':price.product_id,'condition_id':requirement.id,
        'token':prerequisite_token(price,requirement),'description':requirement.description,
        'applies_to':{'valid_from':price.valid_from.isoformat() if price.valid_from else None,
            'valid_until':price.valid_until.isoformat() if price.valid_until else None,
            'group_type':price.group_type,'party_min':price.party_min,'party_max':price.party_max},
        'evidence':[{'source_id':e.source_id,'pointer':e.pointer,'sha256':e.sha256} for e in requirement.evidence],
        'instruction':'Explain this recorded condition and ask whether the guest still wants the relevant option. After an explicit customer acknowledgement, quote again with the real disclosure and customer message IDs. This is not inventory confirmation, a booking, or a waiver. Semantic understanding belongs to the model; program checks only provenance and scope.'}


class InvalidAcknowledgement(ValueError):
    def __init__(self,reason):
        super().__init__(reason)
        self.tool_result={'status':'invalid_arguments','code':'invalid_price_acknowledgement',
            'reason':reason,'state_changed':False,'retryable':True,
            'correction':'Use the current product prerequisite token and original messages from this conversation. Read history if needed; do not invent consent or disclose another conversation.'}


def validate_acknowledgements(db,session,snapshot,args):
    graph=Catalog.model_validate(snapshot['catalog'])
    allowed={prerequisite_token(p,r) for p in graph.prices for r in p.prerequisites
        if p.product_id==args['product_id'] and p.status=='approved' and p.audience=='customer'
        and p.kind=='retail' and r.status=='approved'}
    seen=set()
    for ack in args['acknowledgements']:
        token=ack['token']
        if token not in allowed or token in seen:
            raise InvalidAcknowledgement('Unknown, stale, foreign-product or duplicate prerequisite token')
        disclosure=db.get(Record,ack['disclosure_source_id'])
        customer=db.get(Record,ack['customer_source_id'])
        if (not disclosure or not customer or any(r.kind!='message' or r.owner!=session.id for r in (disclosure,customer))
                or disclosure.payload.get('role')!='assistant' or customer.payload.get('role')!='user'):
            raise InvalidAcknowledgement('Acknowledgement requires a real advisor/assistant explanation followed by a customer message in this conversation')
        if customer.created_at<=disclosure.created_at:
            raise InvalidAcknowledgement('Customer acknowledgement must follow the explanation')
        if not ack['quote'].strip() or ack['quote'] not in customer.payload.get('content',''):
            raise InvalidAcknowledgement('Customer acknowledgement excerpt does not match')
        if disclosure.payload.get('release_id') not in (None,session.payload['release_id']):
            raise InvalidAcknowledgement('Explanation belongs to a different release; explain the current condition')
        seen.add(token)
    return seen
