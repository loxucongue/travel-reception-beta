"""Review two explicitly inherited 2027 tariffs, not the whole old price book."""
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from beta.catalog import Catalog
from scripts.restore_clean_dependencies_20261212 import SOURCE,EXPECTED_SHA

OUT=ROOT/'private/clean-dependencies-20261212-v5'
BASE=ROOT/'private/clean-dependencies-20261212-v3/catalog.json'
LINKS={'au-cn-p11':('peach_11d_2027',12780,3200),'au-cn-p9':('peach_9d_2027',10780,2700)}


def restore_prices(base,snapshot,sha):
    if sha!=EXPECTED_SHA:raise ValueError('Unreviewed source')
    result=deepcopy(base); audit=[]
    for product,(old,base_amount,room_amount) in LINKS.items():
        entity=next(e for e in result['entities'] if e['id']==product)
        route=snapshot['skills']['routes'][old]
        party=route['party_pricing']; calendar=route['departure_availability']
        if (party['base_price_cny']!=base_amount or party['currency']!='CNY' or
            party['discount_progression']!={'starts_at':4,'party_size_step':2,'amount_step_cny':200} or
            party['private_supplements_per_person']!={'4':400,'6':0} or
            party['auto_quote_party_size_max']!=6 or calendar['years']!=[2027] or
            calendar['ranges']!=[['03-20','04-10']] or calendar['weekdays']!=[4,5,6,0]):
            raise ValueError('Reviewed tariff changed')
        price_index,price_fact=next((i,f) for i,f in enumerate(route['facts']) if f['id'].endswith('.price'))
        price_line=next(line for line in price_fact['text'].splitlines() if line.startswith('標準6人小團'))
        if f'{base_amount:,}' not in price_line or f'{room_amount:,}' not in price_line:
            raise ValueError('Displayed tariff and calculator disagree')
        qualifier=next(f for f in entity['facts'] if f['id']==product+'-market-scope')
        if 'reuses Taiwan 1.0' not in qualifier['value']['base_product_relationship']:
            raise ValueError('Explicit current inheritance missing')

        def proof(path,value):
            return {'source_id':'production-runs-private.json','sha256':sha,
                'pointer':f'run:15900/input_snapshot/skills/routes/{old}/{path}',
                'quote':value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,sort_keys=True),
                'source_kind':'business_document'}

        # Field-level proof deliberately omits old advertisement templates,
        # legacy_offer_price_cny and the superseded global 30-day rule.
        evidence=[proof('party_pricing/'+key,party[key]) for key in
            ('base_price_cny','currency','discount_progression','private_supplements_per_person','source_ref')]
        evidence += [proof('departure_availability/'+key,calendar[key]) for key in ('years','ranges','weekdays')]
        evidence += [proof(f'facts/{price_index}',price_line),*deepcopy(qualifier['evidence'])]
        condition={'id':product+'-clean-price-scope','key':'price_scope',
            'value':'仅本中文导游产品2027年3月20日至4月10日的报价条件，两人一房。独团人数只按已列档位；未列日期、儿童及英文/双语导游另核价。人数优惠已计入，不再叠加旧活动价。价格不代表成团、库存或证件办理已确认；办理条件读取新版证件资料。',
            'scope':{'product_ids':[product]},'evidence':evidence,'audience':'customer','status':'approved'}
        offers=[]
        for number in range(1,7):
            discount=200*max(0,(number-4)//2+1)
            for group in ['shared',*(['private'] if number in (4,6) else [])]:
                supplement=party['private_supplements_per_person'][str(number)] if group=='private' else 0
                id=f'{product}-clean-2027-{group}-{number}';offers.append(id)
                result['prices'].append({'id':id,'product_id':product,'supplier_id':entity['supplier_id'],
                    'audience':'customer','kind':'retail','amount':str(Decimal(base_amount+supplement-discount)),
                    'currency':'CNY','unit':'person','valid_from':'2027-03-20','valid_until':'2027-04-10',
                    'party_min':number,'party_max':number,'group_type':group,'children':'unknown',
                    'conditions':[],'status':'approved','evidence':evidence,
                    'eligibility':{'weekdays':calendar['weekdays'] if group=='shared' else [],
                        'minimum_notice_days':0,'evidence':evidence,'status':'approved'},
                    'calculation':{'base_amount':base_amount,'adjustments':[
                        {'label':'独团加价（已计入）','amount':supplement},
                        {'label':'人数优惠（已计入）','amount':-discount}],
                        'evidence':evidence,'status':'approved'}})
        entity['offer_ids'] += offers
        # All executable applicability is now in the typed product, date,
        # party, group, children, eligibility and calculation fields above.
        # These remaining statements describe the fare scope, not another
        # opaque condition authorizing calculation.
        entity['facts'].append(condition)
        result['financial_terms'].append({'id':product+'-clean-price-scope-term',
            'product_id':product,'kind':'pricing_condition','description':condition['value'],
            'valid_from':'2027-03-20','valid_until':'2027-04-10',
            'evidence':evidence,'audience':'customer','status':'approved'})
        room={'id':product+'-clean-room-2027','product_id':product,'kind':'room_supplement',
            'description':'本报价范围内，一人单独住一间的全程房差；不推定独行客人一定单住。',
            'amount':room_amount,'currency':'CNY','unit':'person_trip',
            'valid_from':'2027-03-20','valid_until':'2027-04-10',
            'conditions':['仅客户选择单住且对应报价适用时计入；房型和库存仍需确认。'],
            'evidence':evidence,'audience':'customer','status':'approved',
            'calculation':{'offer_ids':offers,'evidence':evidence,'status':'approved'}}
        result['financial_terms'].append(room)
        retired=[]
        for f in entity['facts']:
            if f['key']=='price_status':
                retired.append(deepcopy(f));f['status']='retired'
        entity['facts'].append({'id':product+'-clean-price-availability','key':'price_status',
            'value':'已有经开发审核的2027年桃花季中文产品报价及单住房差，按日期、人数和团型通过报价工具读取。未列条件仍需核实；不是实时库存确认。',
            'scope':{'product_ids':[product]},'evidence':evidence,'audience':'customer','status':'approved'})
        qualifier['value']['unresolved_base_material']='已恢复经审查的团型、包含/不含、简明介绍及2027年桃花季适用报价。未核实住宿/设备、旧宣传和范围外报价未恢复。'
        audit.append({'product':product,'offer_ids':offers,'room_term_id':room['id'],
            'retired_import_status':retired,'reason':'New HTML explicitly inherits the Taiwan tariff; source facts and active calculation agree on base fare. Apply sourced cumulative party discount once; discard legacy promotion, template claims and old permit policy.',
            'condition_conversion':{'year_and_season':'valid_from/valid_until','party_and_group':'party_min/party_max/group_type',
                'weekday':'eligibility.weekdays','discount':'calculation (already included)',
                'children':'children=unknown','single_room':'separate FinancialTerm with linked offer IDs',
                'language_and_fare_scope':'product-scoped fact and pricing_condition returned with quote',
                'legacy_30_day_policy':'not restored; current permit knowledge applies separately'},
            'approval':'development_rehearsal_only','source_sha256':sha})
    return Catalog.model_validate(result).model_dump(mode='json'),audit


if __name__=='__main__':
    raw=(ROOT/SOURCE).read_bytes();sha=hashlib.sha256(raw).hexdigest()
    snapshot=json.loads(next(r for r in json.loads(raw)['runs'] if r['id']==15900)['input_snapshot'])
    graph,audit=restore_prices(json.loads(BASE.read_text('utf8')),snapshot,sha)
    OUT.mkdir(exist_ok=True)
    for name,value in [('catalog.json',graph),('price-review.json',audit)]:
        target=OUT/name;content=json.dumps(value,ensure_ascii=False,indent=2)
        if target.exists() and target.read_text('utf8')!=content:raise ValueError('Preserve prior candidate')
        target.write_text(content,'utf8')
    print(json.dumps({'restored_prices':16,'restored_room_terms':2,'products':list(LINKS)}))
