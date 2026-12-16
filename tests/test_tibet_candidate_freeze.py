"""Exercise the offline entry points only, with no private fixtures or model calls."""
import json

import pytest

from scripts import tibet_advisor_20261216 as advisor
from scripts import tibet_reviewed_catalog_20261216 as review


@pytest.mark.parametrize('script,filename', [
    (advisor, 'candidate.json'), (review, 'reviewed-candidate.json')])
def test_frozen_rehearsal_keeps_original_bytes(tmp_path, monkeypatch, script, filename):
    out = tmp_path / 'trial'
    candidate = {'digest': 'same-pin', 'catalog': {'prices': []}, 'note': '首次'}
    monkeypatch.setattr(script, 'OUT', out)
    monkeypatch.setattr(script, 'build', lambda: candidate)
    monkeypatch.setattr(review, 'reviewed', lambda parent, document: parent)
    script.main()
    target = out / filename
    assert json.loads(target.read_text('utf8')) == candidate

    # An equivalent snapshot may have different whitespace from a previous run.
    original = json.dumps(candidate, indent=2).encode()
    target.write_bytes(original)
    script.main()
    assert target.read_bytes() == original
    candidate['note'] = 'changed contents, same declared digest'
    with pytest.raises(ValueError, match='frozen candidate'):
        script.main()
    assert target.read_bytes() == original

    target.write_bytes(b'{')
    with pytest.raises(json.JSONDecodeError):
        script.main()
    assert target.read_bytes() == b'{'
