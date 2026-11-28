import importlib.util
import json
from pathlib import Path

spec=importlib.util.spec_from_file_location('source_extract',Path(__file__).parents[1]/'scripts/extract_supplier_sources.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def test_inventory_deduplicates_content_preserves_paths_and_records_failures(tmp_path, monkeypatch):
    source=tmp_path/'supplier';source.mkdir()
    (source/'a.docx').write_bytes(b'same')
    (source/'b.docx').write_bytes(b'same')
    (source/'bad.pdf').write_bytes(b'broken')
    def extract(path,output):
        if path.suffix=='.pdf':raise ValueError('invalid document')
        return [{'pointer':'body/1','text':'original'}],[],[]
    monkeypatch.setattr(module,'extract',extract)
    report=module.inventory(source,tmp_path/'result')
    assert report['status_counts']=={'extracted':1,'duplicate_link':1,'unparsed':1}
    assert len(report['originals'])==3
    for item in report['originals']:
        assert item['audience']=='internal_only'
        if item['status']!='duplicate_link':assert Path(item['backup_path']).exists()
    assert json.loads((tmp_path/'result/manifest.json').read_text())['publication'].startswith('not imported')


def test_reject_output_inside_original_tree(tmp_path):
    import pytest
    with pytest.raises(ValueError):module.inventory(tmp_path,tmp_path/'output')
