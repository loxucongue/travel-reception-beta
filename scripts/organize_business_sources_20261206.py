"""Organize supplied evidence outside the active catalogue. No model/API writes."""
import json
from pathlib import Path
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parents[1]
PRIVATE=ROOT/'private/business-intake-20261206'
OUT=ROOT/'docs/business-import-20261206'

def main():
    manifest=json.loads((PRIVATE/'manifest.json').read_text(encoding='utf8'))
    assets=json.loads((PRIVATE/'asset-validation.json').read_text(encoding='utf8'))
    OUT.mkdir(exist_ok=True,parents=True)
    packages=[]
    for archive in manifest['archives']:
        packages.append({'key':archive['key'],'filename':Path(archive['source_path']).name,
                         'sha256':archive['sha256'],'bytes':archive['bytes'],
                         'files':[{k:e[k] for k in ['name','size','sha256']} for e in archive['entries']]})
    j=next(a for a in manifest['archives'] if a['key']=='jiangnan')
    html_entry=next(e for e in j['entries'] if e['name'].endswith('.html'))
    soup=BeautifulSoup((ROOT/html_entry['path']).read_text(encoding='utf8'),'html.parser')
    names={Path(e['name']).stem.split('_',1)[0]:e['name'] for e in j['entries'] if e['name'].endswith('.jpg')}
    refs=[]
    for table in soup.select('table'):
        if '存檔名稱' not in table.get_text():continue
        for row in table.select('tr')[1:]:
            cells=[c.get_text(' ',strip=True) for c in row.select('td')]
            if len(cells)>=3:
                refs.append({'id':cells[0],'caption':cells[1],'source_status':cells[2],
                             'archive_match':names.get(cells[0]),'resolved':cells[0] in names})
    result={'status':'organized_only_not_imported','authorization':'2026-12-06 new business sources',
            'archives':packages,'images':assets['images'],'file_hash_duplicates':assets['duplicates'],
            'invalid_images':assets['invalid'],'jiangnan_image_table':refs,
            'webpage_status':'Four supplied protected pages returned HTTP 403; bodies not obtained',
            'jiangnan_document':{'name':html_entry['name'],'sha256':html_entry['sha256'],
              'status':'embedded HTML read; not yet compared with the supplied live webpage'},
            'inferences_not_approved':['Asset names label candidates; they do not prove included hotel, transport, oxygen or current availability.',
                'Australia posters provide daily route outlines and accommodation; complete rules, prices and bilingual consistency still need review.']}
    (OUT/'source-inventory.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    stage={'status':'source_extraction_for_review_not_runtime_catalogue','source':html_entry['sha256'],
      'route':{'name':'上海蘇杭烏鎮5天','days':5,'places':['上海','蘇州','烏鎮','杭州'],
        'type':'private_group','minimum_group_advertised':2,'single_customer':'document also permits one person; price missing',
        'year':None,'supplier_legal_entity':None,'service_language':'Chinese guide; other-language arrangements require confirmation',
        'guide':'licensed guide-driver; 8+ passengers may require an additional guide',
        'included':['licensed guide-driver','5/7/9-seat vehicle per party size','4 nights selected four-diamond hotels including one night inside Wuzhen Xizha',
          'hotel breakfast','listed attraction tickets, sightseeing vehicles and reservations','private Shanghai airport pickup and dropoff',
          'West Lake boat gift','Hangzhou footbath gift','Shanghai metro day pass gift','agency liability, vehicle seat and travel accident insurance per source',
          'one bottle of water per person per day','travel assistant reservation assistance'],
        'excluded':['flights','lunch and dinner','Taiwan travel permit handling','guide-driver tips','personal spending'],
        'unknown':['verified day-by-day schedule beyond supplied overview','current validity and holiday date ranges','children price','one-person total','8+ retail price','live hotel/vehicle inventory']},
      'price_source':{'currency':'CNY','unit':'per adult sharing twin room','valid_from':None,'valid_until':None,
        'tiers':[{'adults_min':2,'adults_max':3,'amount':6680},{'adults_min':4,'adults_max':5,'amount':6480},{'adults_min':6,'adults_max':7,'amount':6280}],
        'single_supplement':1100,'holiday_exclusions':['Chinese New Year','May Day','National Day'],
        'status':'source figure only; not a current executable retail quote',
        'internal_8plus_formula':'Source internal formula isolated; must not be exposed or promoted to a reviewed price'},
      'methods':['understand party and interest without repeating known questions','ordered R1 route introduction when appropriate',
        'compare seasonal scenery using the customer travel dates','answer cultural questions with one or two relevant stories',
        'explain actual service value before an optional contact invitation','extend a base route as a reference, subject to timing/transport/price confirmation'],
      'pending_policy_decisions':['30-second introductory trigger','3-hour quote followup versus current 5-minute default',
        'mandatory daily contact invitations and six followups','guaranteed ability to handle all custom requests',
        'fixed sayings claiming attachment delivery failure','Chinese/English natural conversation and proactive-contact boundary'],
      'image_reference_missing':[r for r in refs if not r['resolved']]}
    (OUT/'jiangnan-extracted-review.json').write_text(json.dumps(stage,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'images':len(assets['images']),'image_table_rows':len(refs),'missing':[r['id'] for r in refs if not r['resolved']]},ensure_ascii=False))

if __name__=='__main__':main()
