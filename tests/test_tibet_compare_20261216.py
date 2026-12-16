"""No database, user history, model access or actual image blobs required."""
import copy
import json
from pathlib import Path

import pytest

from scripts import tibet_compare_20261216 as report


T1 = "2026-12-08T01:00:00Z"
T2 = "2026-12-08T01:00:02Z"
T3 = "2026-12-08T02:00:00Z"


def sample():
    def event(when, author, body, private=False):
        return dict(attribution=author, timestamp=when, text=body, private=private,
                    direction="incoming" if author == "customer" else "outgoing")
    case = dict(source_conversation_id=870, mode="sales", privacy_review="reviewed", held_out=False,
                turns=["請問\n費用？", "謝謝"], turn_times=[T2, T3], timeline=[
                    event(T1, "customer", "請問"), event(T2, "customer", "費用？"),
                    dict(event(T2, "ai", "LINE ID: annalee"), attachment_count=1),
                    event(T2, "ai", "internal note", True),
                    event(T2, "inferred_human", "hello@example.org"),
                    event(T2, "other", "unknown author"), event(T3, "customer", "謝謝")])
    rows = [dict(input=text, source_turn=i, output="我可以整理給您", business_time=time,
                 job_status="completed", terminal_action="consultation", metrics={"sent": False},
                 tool_evidence=[]) for i, (text, time) in enumerate(zip(case["turns"], case["turn_times"]), 1)]
    return dict(case=case, dialogue=rows, digest="a" * 64, customer_tape_complete=True,
                tail={"through": T3}, model_spec={"model": "deepseek-flash"})


def test_grouped_original_stays_chronological_private_and_unattributed_excluded():
    case = sample()["case"]
    original = report.history(case)
    assert original["actors"] == dict(agent=1, advisor=1, guest=3)
    assert [r.get("anchor") for r in original["turns"]] == [1, None, None, None, 2]
    assert original["turns"][2]["items"][-1] == dict(missing=1)
    for detail in ("annalee", "internal note", "unknown author", "example.org"):
        assert detail not in str(original)
    case["timeline"][1]["text"] = "另一個問題"
    with pytest.raises(ValueError, match="History differs"):
        report.history(case)


@pytest.mark.parametrize("field,value", [("held_out", True), ("privacy_review", "pending")])
def test_only_previously_reviewed_history(field, value):
    case = sample()["case"]
    case[field] = value
    with pytest.raises(ValueError):
        report.history(case)


def test_identifier_contacts_and_urls_masked_without_removing_price_or_date():
    value = report.redact("LINE ID applewood，微信號：my_id123，微信 wxid_example，"
                          "www.example.com，+1 202 555 0146，2027-03-21 每人 10800")
    assert all(v not in value for v in ("applewood", "my_id123", "example", "0146"))
    assert "2027-03-21 每人 10800" in value


def test_partial_node_and_same_customer_sequence_are_distinct():
    tape = sample()
    source = copy.deepcopy(tape["case"])
    assert report.align(tape, source)[2] == "full"
    tape["dialogue"] = tape["dialogue"][:1]
    assert report.align(tape, source)[2] == "partial"
    tape["dialogue"] = sample()["dialogue"][1:]
    with pytest.raises(ValueError, match="Unmatched customer"):
        report.align(tape, source)
    tape["replay_kind"] = "node"
    assert report.align(tape, source)[1:] == ([2], "node")
    tape["dialogue"][0]["business_time"] = T1
    with pytest.raises(ValueError, match="Unmatched customer"):
        report.align(tape, source)


def test_only_rehearsal_receipts_no_effects_from_speculative_actions(tmp_path):
    tape = sample()
    row = tape["dialogue"][0]
    row["tool_evidence"] = [
        dict(name="present", result=dict(status="success", kind="introduction", complete=True,
                                        items=[dict(kind="text", value="風景")], presentation_id="shown")),
        dict(name="present", result=dict(status="success", kind="introduction", complete=True,
                                        items=[dict(kind="text", value="不重複")], already_presented=True)),
        dict(name="quote", record_id="q", result=dict(status="success",
             conditional_offers=[dict(amount="5800", currency="CNY", internal="private fee")])),
        dict(name="present", result=dict(status="success", quote_source_id="q", presentation_id="price")),
    ]
    row["terminal_action"] = "contact_invitation"
    row["job_id"] = "job-1"
    row["invitation_history"] = dict(recorded_contact_invitations=[
        dict(job_id="job-1", message_id="msg-one", delivery_confirmed=False),
        dict(job_id="job-1", message_id="msg-one", delivery_confirmed=False),
        dict(job_id="some-past-job", message_id="msg-other", delivery_confirmed=False)])
    tape["dialogue"].append(dict(business_time=T3, metrics={}, job_status="completed", tool_evidence=[],
                                 terminal_action="wait", output=""))
    result = report.branch(tape, tape["case"], {}, {}, tmp_path)
    assert result["kind"] == "full"
    assert result["stats"] == dict(intro=1, invite=1, wait=1, images=0)
    assert "不重複" not in str(result) and "private fee" not in str(result)
    assert result["turns"][0]["items"][1]["basis"] == "有条件价"
    assert result["turns"][2]["scheduled"] and not result["turns"][2]["items"]
    row.pop("invitation_history")
    assert "invite" not in report.branch(tape, tape["case"], {}, {}, tmp_path)["stats"]
    row["tool_evidence"][0]["result"]["delivery_confirmed"] = True
    with pytest.raises(ValueError, match="rehearsal"):
        report.align(tape, tape["case"])


def put(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf8")


def extract(path):
    page = Path(path).read_text("utf8")
    payload = page.split('id="evidence">', 1)[1].split("</script>", 1)[0]
    return json.loads(payload)["threads"][0]["versions"]


def test_report_only_compares_matching_data_and_uses_case_id_not_arm_filename(tmp_path, monkeypatch):
    monkeypatch.setattr(report, "CASES", [("pair", 870, "复核用例", 1, "是否答到问题？")])
    monkeypatch.setattr(report, "BASE", tmp_path / "base")
    old = sample()
    put(report.BASE / "pair/trial/D/870-B-1.json", old)
    folder = tmp_path / "candidate/trial/D"
    out = tmp_path / "report.html"
    assert extract(report.build_report(out, folder))[2] == dict(kind="missing", turns=[])
    new = sample()
    new["digest"] = "f" * 64
    new["dialogue"][0]["output"] = "</script><script>injected()</script>"
    path = folder / "run-870-Flash.json"
    put(path, new)
    versions = extract(report.build_report(out, folder))
    assert [v["kind"] for v in versions] == ["history", "full", "full"]
    assert "<script>injected()" not in out.read_text("utf8")
    assert versions[2]["digest"] == "f" * 10
    new["dialogue"][1]["input"] = "改寫客人的問題"
    put(path, new)
    with pytest.raises(ValueError, match="Unmatched customer"):
        report.build_report(out, folder)
    put(folder / "870-A-1.json", old)
    with pytest.raises(ValueError, match="Multiple candidate"):
        report.build_report(out, folder)


def test_later_run_replaces_earlier_attempt_and_reviewer_notes_are_bound_to_bytes(tmp_path,monkeypatch):
    from hashlib import sha256
    monkeypatch.setattr(report,'CASES',[('pair',870,'test',1,'review')])
    monkeypatch.setattr(report,'BASE',tmp_path/'base')
    old=sample()
    put(report.BASE/'pair/trial/D/870-B-1.json',old)
    put(tmp_path/'one/870-B-2.json',old)
    later=tmp_path/'two/870-B-3.json'
    put(later,{**old,'failure':'timeout','digest':'d'*64})
    notes=tmp_path/'review.json'
    put(notes,{'870':{'sha256':sha256(later.read_bytes()).hexdigest(),'notes':{'0':'Wait for evidence'}}})
    def render():
        return extract(report.build_report(tmp_path/'result.html',tmp_path/'one',later=later.parent,notes=notes))[2]
    assert render()['kind']=='partial'
    assert render()['turns'][0]['review']=='Wait for evidence'
    put(later,old)
    with pytest.raises(ValueError,match='another run'):
        render()
