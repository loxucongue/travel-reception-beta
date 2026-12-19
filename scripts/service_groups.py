"""Build the independent business-group arm without enabling the candidate anywhere."""
from copy import deepcopy
import json
import os
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.config import digest

SOURCE = Path(__file__).resolve().parents[1]/'seed'/'service-groups-20261219.json'


def with_service_groups(snapshot, *, source=SOURCE):
    if (not snapshot['trial_only']
            or snapshot['digest'] != digest({k:v for k,v in snapshot.items() if k != 'digest'})):
        raise ValueError('Expected an intact trial snapshot')
    cfg = deepcopy(snapshot['config'])
    if cfg.get('service_groups'):
        raise ValueError('Do not overwrite an existing group version')
    cfg['service_groups'] = json.loads(Path(source).read_text(encoding='utf8'))
    if not cfg['service_groups']:
        raise ValueError('Missing reviewed service groups')
    with patch.dict(os.environ, MODEL_PROFILES=json.dumps({cfg['provider']:snapshot['model_spec']}),
                    PAID_MODELS_ENABLED='false'):
        result = compile_catalog_release(cfg, deepcopy(snapshot['catalog']), trial=True)
    release_tool_contracts(result)
    if (any(result[k] != snapshot[k] for k in ('catalog','model_spec','rules','tool_contracts'))
            or {k:v for k,v in result['config'].items() if k != 'service_groups'} != snapshot['config']):
        raise ValueError('Primary trial changed outside service group data')
    return result


def verify_service_groups(snapshot, root=SOURCE.parents[1]):
    """Exercise all scoped language projections and verify the actual image files offline."""
    from beta.catalog_service import CatalogService
    from beta.service_groups import menu, show
    groups = snapshot['config']['service_groups']
    materials = {m['id']:m for m in snapshot['catalog']['materials']}
    checked = set()
    projections = 0
    services = {}
    for key, group in groups.items():
        pid, mode = group['product_id'], group['mode']
        if mode not in services:
            services[mode] = CatalogService(snapshot['catalog'],mode=mode)
        for market in group['markets']:
            offered = menu(snapshot, pid, mode, market)[key]
            for locale in offered['languages']:
                lang, _, script = locale.partition('_')
                result = show(services[mode],pid,lang,key,group,market,script)
                if result['status'] != 'success' or result['detail']['locale'] != locale:
                    raise ValueError('Advertised group could not be displayed')
                card = result['cards'][0]
                if [x['id'] for x in card['material_references']] != result['detail']['material_ids']:
                    raise ValueError('Unexpected group photo order')
                for mid in result['detail']['material_ids']:
                    if mid in checked:
                        continue
                    photo=materials[mid]
                    path=(root/photo['blob_path']).resolve()
                    if (not path.is_relative_to(root.resolve())
                            or sha256(path.read_bytes()).hexdigest()!=photo['sha256']):
                        raise ValueError('Missing or stale group image')
                    checked.add(mid)
                projections += 1
    return dict(groups=len(groups), projections=projections, photos=len(checked))
