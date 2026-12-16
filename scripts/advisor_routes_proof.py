"""Check rehearsal route packages in every configured mode, and build the local sales preview."""
from datetime import date
import json

from beta.catalog_service import CatalogService
from beta.scoped_rules import permission_denied
from scripts.advisor_quality_cycle import WORK, compile_candidate, require
from scripts.tibet_preview_20261216 import write_preview


def check_modes(snapshot):
    graph = snapshot['catalog']
    routes = [r['id'] for r in graph['entities'] if r['kind'] == 'route' and r['status'] == 'approved']
    packages = [p for p in graph['introductions'] if p['status'] == 'approved']
    require(sorted(p['product_id'] for p in packages) == sorted(routes), 'Check missing or duplicate packages')
    result = {}
    for mode in snapshot['config']['modes']:
        service = CatalogService(graph, today=date(2026,12,16), mode=mode)
        for lang in ('zh','en'):
            key = mode + '/' + lang
            result[key] = {'available': [],'out_of_scope': []}
            for package in packages:
                rid = package['product_id']
                reply = service.introduce([rid],lang)
                if package['service_modes'] and mode not in package['service_modes']:
                    require(reply['status'] == 'insufficient_data' and not reply.get('items'), 'Leaked package')
                    result[key]['out_of_scope'].append(rid)
                    continue
                require(not permission_denied(snapshot, 'present', [rid], mode), 'Display policy conflict')
                require(reply['status'] == 'success' and reply['package_id'] == package['id'] and
                        [m['id'] for m in reply['items']] == [m['id'] for m in package['items']],
                        'Check display source and order')
                result[key]['available'].append(rid)
    return result


if __name__ == '__main__':
    snap = compile_candidate()
    modes = check_modes(snap)
    write_preview(snap, WORK/'线路图文预览.html', all_routes=True)
    (WORK/'intro-check.json').write_text(json.dumps(dict(candidate=snap['digest'],modes=modes),
                                                 ensure_ascii=False, indent=2), encoding='utf8')
    print({k:len(r['available']) for k,r in modes.items()})
