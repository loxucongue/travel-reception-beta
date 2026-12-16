import re

import pytest

from scripts import advisor_feedback_audit as audit


def test_cases_individually_accounted_for_without_private_input():
    audit.check_published()
    rows = audit.read(audit.SEED)
    assert set(r["surface"] for r in rows) == set(audit.PATHS)
    for surface in audit.PATHS:
        label, function, py, test = audit.mechanism(surface)
        assert label and function and "#L" in py and test.endswith(".py")
    page = audit.OUTPUT.read_text("utf-8")
    assert re.findall(r'<article .*? id="(F\d{3})">', page) == audit.IDS
    assert "未执行付费模型回放" in page
    for row in rows:
        assert audit.escape(row["method"]) in page
        assert audit.escape(row["check"]) in page
    for forbidden in ("server_id", "local_id", "blob_path", "sk-", "wxid_", "http://", "https://"):
        assert forbidden not in page


@pytest.mark.parametrize("field", ["id", "method", "check", "surface", "bindings"])
def test_no_omissions_or_reused_findings(field):
    rows = audit.read(audit.SEED)
    rows[-1][field] = {"bindings": [], "surface": "unknown"}.get(field, rows[0][field])
    with pytest.raises(ValueError):
        audit.validate(rows, audit.read(audit.INDEX))


def test_bindings_require_precise_approved_customer_scope():
    fact = dict(id="truth", key="overnight", status="approved", audience="customer")
    entity = dict(id="plan", status="approved", facts=[fact])
    photo = dict(id="asset", status="approved", usage_permission={"state": "known", "value": True})
    trial = {"config": {}, "catalog": {"entities": [entity], "materials": [photo],
                                        "prices": [dict(product_id="other", status="approved")]}}
    assert audit.binding(trial, "f.plan.overnight")
    assert not audit.binding(trial, "f.other.overnight")
    assert not audit.binding(trial, "q.plan")
    fact["audience"] = "internal"
    assert not audit.binding(trial, "f.plan.overnight")
    fact.update(status="retired", audience="customer")
    assert not audit.binding(trial, "f.plan.overnight")
    assert audit.binding(trial, "u.asset")
    photo["usage_permission"]["value"] = False
    assert not audit.binding(trial, "u.asset")


@pytest.mark.skipif(not audit.ORIGINAL.is_file(), reason="原始反馈登记留在受控工作区")
def test_each_case_bound_to_original_message_indices():
    source, old, rows = audit.read(audit.ORIGINAL), audit.read(audit.INDEX), audit.read(audit.SEED)
    audit.validate(rows, old, source)
    old["entries"][62]["message_indices"] = []
    with pytest.raises(ValueError, match="F063"):
        audit.validate(rows, old, source)


@pytest.mark.skipif(not all(p.is_file() for p in (audit.ORIGINAL, audit.BASELINE, audit.DEFAULT)),
                    reason="双版本候选和原始登记仅保存在本地")
def test_trial_candidate_bindings_and_evidence_change():
    snap = audit.read(audit.DEFAULT)
    rows = audit.audit(snap)
    audit.compare(rows, audit.read(audit.BASELINE))
    assert not [r for r in rows if r["missing"]]
    assert "w.tw" in rows[91]["added"]
    assert "j.au-cn-p11" in rows[120]["added"]
    assert rows[129]["state"] == "REVIEW"
    assert rows[115]["state"] == "DATA"
    if audit.PRIOR.is_file() and audit.SECOND.is_file():
        audit.check_revision(rows, snap, audit.read(audit.PRIOR), audit.read(audit.SECOND))
    report = audit.render(rows, snap["digest"])
    assert snap["digest"] in report and "缺少定位 0 处" in report
    snap["config"]["identity"] = "untracked change"
    with pytest.raises(ValueError, match="指纹"):
        audit.audit(snap)


def test_market_and_product_examples_cannot_fulfil_another_scope():
    example = dict(mode="sales", occasion="scheduled", status="candidate")
    trial = {"catalog": {"entities": [dict(id="au-cn-p11", status="approved")]},
             "config": {"advisor_examples": [example]}}
    ref = "a.sales.scheduled"
    assert audit.binding(trial, ref)
    assert not audit.binding(trial, ref + ".tw")
    assert not audit.binding(trial, ref + ".au-cn-p11")
    example["market"] = "tw"
    assert not audit.binding(trial, ref)
    assert audit.binding(trial, ref + ".tw")
    assert not audit.binding(trial, ref + ".au-cn-p11")
    del example["market"]
    example["product_ids"] = ["au-cn-p11"]
    assert not audit.binding(trial, ref)
    assert not audit.binding(trial, ref + ".tw")
    assert audit.binding(trial, ref + ".au-cn-p11")
    example["status"] = "retired"
    assert not audit.binding(trial, ref + ".au-cn-p11")

def test_static_promotions_and_scope_review_need_no_private_snapshots(monkeypatch):
    real_read = audit.read
    def repo_only(path):
        assert path in (audit.INDEX, audit.SEED)
        return real_read(path)
    monkeypatch.setattr(audit, "read", repo_only)
    audit.check_published()
    rows = audit.read(audit.SEED)
    assert [row["id"] for row in rows if "before" in row] == [
        "F003", "F018", "F028", "F034", "F039", "F041", "F048", "F051",
        "F084", "F087", "F090", "F142"]
    assert [rows[i - 1]["state"] for i in (60, 98, 115)] == ["REVIEW", "PART", "REVIEW"]
    assert "s.introduction" in rows[33]["bindings"]
    assert "d.tibet" in rows[59]["bindings"] and "d.tibet" in rows[114]["bindings"]


def test_example_discloses_automatic_evidence_conditions():
    example = dict(mode="sales", occasion="introduced", status="candidate",
                   product_ids=["p"], after_dimensions=["route_outline"], after_fields=["duration"])
    trial = {"catalog": {"entities": [dict(id="p", status="approved")]},
             "config": {"advisor_examples": [example]}}
    label, _ = audit.binding(trial, "a.sales.introduced.p")
    assert "自动示范须命中其一" in label
    assert "duration" in label and "route_outline" in label


def test_transport_and_advisor_revisions_do_not_claim_new_acceptances():
    rows = audit.read(audit.SEED)
    assert [r["id"] for r in rows if r.get("final_check")] == [
        "F007", "F051", "F063", "F069", "F084", "F092", "F127", "F136"]
    for product in ("au-cn-a10", "au-cn-b8", "au-cn-l8"):
        for key in ("included", "route_outline"):
            assert f"f.{product}.{key}" in rows[68]["bindings"]
    assert rows[135]["state"] == "PART"
    assert audit.without_evidence({"value": [{"text": "A", "evidence": ["new"]}]}) == {
        "value": [{"text": "A"}]}
