"""Build a source-verified review pack; never approves data or changes runtime."""
import hashlib
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build():
    catalog = json.loads((ROOT / 'seed/catalog-separated.json').read_text(encoding='utf8'))
    materials = json.loads((ROOT / 'seed/materials.json').read_text(encoding='utf8'))
    products, issues = [], []
    for route in catalog['routes']:
        if route['destinations'] != ['西藏']:
            continue
        path = ROOT / 'seed/legacy' / route['source']['source_id']
        raw = path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == route['source']['sha256'], path
        original = json.loads(raw)
        facts = []
        for index, fact in enumerate(original.get('knowledge_facts', [])):
            facts.append({'id': route['id'] + ':' + str(index), 'legacy_id': fact['id'],
                          'original': fact['text'], 'source': {**route['source'], 'pointer': '/knowledge_facts/' + str(index)},
                          'status': 'pending_review', 'approved_fact': None,
                          'method_or_policy': None})
        prices = [p for p in catalog['offers'] if p['route_id'] == route['id']]
        linked = [m for m in materials if route['id'] in m.get('route_ids', [])]
        missing = sorted(set(route['material_ids']) - {m['id'] for m in linked})
        # Exact source field routing, not semantic classification of dialogue.
        policies = {k: {'original': original[k], 'source_pointer': '/' + k, 'status': 'pending_review'}
                    for k in ('ai_guidance', 'required_slots', 'large_party', 'departure_availability',
                              'party_pricing', 'entry_comparison', 'fixed_answers') if k in original}
        products.append({'id': route['id'], 'name': route['name'], 'source': route['source'],
                         'status': 'pending_review', 'facts': facts, 'price_candidates': prices,
                         'policy_review': policies, 'material_references': linked,
                         'missing_material_ids': missing,
                         'content_groups': original.get('content_groups', {})})
        if missing:
            issues.append({'product': route['id'], 'kind': 'missing_material', 'ids': missing})
    return {'scope': 'Tibet only', 'runtime_enabled': False, 'products': products, 'issues': issues,
            'limitations': ['Global knowledge and database overrides not reconciled',
                            'Source integrity is not business approval',
                            'No semantic extraction or price approval performed']}


if __name__ == '__main__':
    pack = build()
    out = ROOT / 'docs/tibet-stage1'
    out.mkdir(exist_ok=True)
    target = out / 'review-pack.json'
    target.write_text(json.dumps(pack, ensure_ascii=False, indent=2), encoding='utf8')
    rows = []
    for p in pack['products']:
        details = ''.join('<details><summary>' + html.escape(f['legacy_id']) + '</summary><p>' +
                          html.escape(f['original']) + '</p><small>' + html.escape(f['source']['pointer']) +
                          '</small></details>' for f in p['facts'])
        rows.append('<h2>' + html.escape(p['name']) + '</h2><p>事实原文 ' + str(len(p['facts'])) +
                    '；价格候选 ' + str(len(p['price_candidates'])) + '；素材引用 ' +
                    str(len(p['material_references'])) + '；缺失引用 ' + str(len(p['missing_material_ids'])) +
                    '</p>' + details)
    (out / 'review.html').write_text('''<!doctype html><html lang="zh"><meta charset="utf-8"><title>西藏资料审核底稿</title>
<style>body{max-width:1000px;margin:40px auto;padding:20px;font:17px/1.7 system-ui}details{border-bottom:1px solid #ddd;padding:10px}p{white-space:pre-wrap}small{color:#555}</style>
<h1>第二阶段：西藏资料审核底稿</h1><p>2026-11-29。此为来源核对与审核准备，不是已批准知识库。所有事实原文完整保留，未使用旧版删句结果代替原文。</p>
<p>为什么：把真实产品内容和旧接待指令分开，避免用提示词补丁修复资料错误。做了什么：验证原件哈希、保留逐段来源、分离报价候选与明确的策略字段、核对素材引用。结果：下列资料可逐项审核，尚不进入运行版本。</p>
<p>待完成：全局知识及数据库覆盖核对；混合段落语义拆分；报价条件计算验证；素材实体文件核验；业务确认。不能凭 imported 状态自动批准，不将来源存在等同事实正确。没有新增模型费用或部署。</p>''' + ''.join(rows) + '</html>', encoding='utf8')
    print(json.dumps({'products': len(pack['products']), 'facts': sum(len(p['facts']) for p in pack['products']),
                      'prices': sum(len(p['price_candidates']) for p in pack['products']),
                      'issues': len(pack['issues']), 'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}))
