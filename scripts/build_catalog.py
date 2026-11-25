import sys,json
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from beta.catalog_import import build_catalog

bundle=json.loads(Path('private/deployed-business-bundle.json').read_text(encoding='utf8'))
enabled=bundle['config']['routing']['enabled_route_variants']
catalog=build_catalog('seed/legacy',enabled,'seed/catalog.json')
print(json.dumps({'counts':catalog['counts'],'missing_routes':catalog['missing_routes']},ensure_ascii=False))
