import json
import pytest
from pydantic import ValidationError
from beta.catalog_release import default_configuration, compile_catalog_release
from beta.catalog_runtime import prompt
from beta.catalog_actions import read_call


def test_directory_uses_authored_summary_and_loading_returns_whole_method():
    cfg = default_configuration('test')
    summary = 'When choosing among options: ' + 'relevant context ' * 12
    body = 'Full method not part of the directory. ' * 20
    cfg['skills']['discovery'] = {'summary': summary, 'instructions': body}
    snapshot = compile_catalog_release(cfg, {}, trial=True)
    text = prompt(snapshot, 'sales')
    directory = json.loads(next(line for line in text.splitlines() if line.startswith('{')))
    assert next(s for s in directory['skills'] if s['name'] == 'discovery')['summary'] == summary
    assert body not in text
    assert read_call(snapshot, 'load_skill', {'name': 'discovery', 'entity_ids': []})['instructions'] == body


def test_disabling_loader_removes_directory_and_methods():
    cfg = default_configuration('test')
    cfg['tools'].remove('load_skill')
    snapshot = compile_catalog_release(cfg, {}, trial=True)
    assert snapshot['config']['skills'] == {}
    assert snapshot['config']['skill_requirements'] == {}
    assert snapshot['config']['scoped_methods'] == {}


def test_string_skill_requires_explicit_draft_conversion():
    cfg = default_configuration('test')
    cfg['skills']['discovery'] = 'Old opaque method'
    with pytest.raises(ValidationError):
        compile_catalog_release(cfg, {}, trial=True)
