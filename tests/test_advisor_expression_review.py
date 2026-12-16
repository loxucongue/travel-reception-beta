"""Synthetic files only. Exercise the same tape and event checks as the phone report."""
from copy import deepcopy
from hashlib import sha256
import json

import pytest

from scripts import advisor_decisions_view_20261216 as viewer
from scripts import advisor_expression_review as review


@pytest.fixture
def trial(tmp_path, monkeypatch):
    monkeypatch.setattr(review, "PRIVATE", tmp_path / "private")
    monkeypatch.setattr(viewer, "ROOT", tmp_path)
    folder = review.PRIVATE / "trial" / "D"
    folder.mkdir(parents=True)
    catalog = folder / "catalog.json"
    review.save(catalog, {"materials": []})
    times = ["2026-12-12T15:23:04Z", "2026-12-14T07:15:01Z"]
    case = dict(source_conversation_id=42, privacy_review="reviewed", held_out=False,
                turns=["PRIVATE_INPUT", "another"], turn_times=times)
    profile = dict(model="deepseek-flash")
    review.save(folder.parent / "manifest.json", dict(
        digest="a" * 64, model_spec=profile, cases=[case],
        files={catalog.relative_to(tmp_path).as_posix(): sha256(catalog.read_bytes()).hexdigest()}))
    rows = [dict(input=q, output="PRIVATE_REPLY", job_status="completed", business_time=at,
                 tool_evidence=[]) for q, at in zip(case["turns"], times)]
    rows.extend([dict(job_id="timer", job_status="evaluation_pending"),
                 dict(job_id="timer", job_status="completed", terminal_action="wait", tool_evidence=[])])
    path = folder / "42-B-1.json"
    review.save(path, dict(case=case, arm="B", repeat=1, digest="a" * 64, model_spec=profile,
                          dialogue=rows, customer_tape_complete=True, tail=True,
                          quality_verdict={"acceptable": True}))
    return path


def filled(blank):
    form = deepcopy(blank)
    form.update(来源="开发复核", 复核人="测试用例")
    for row in form["会话"].values():
        row.update(总评="客户没有提出新问题，等待合适。", 红线={})
        for k, v in row["评分"].items():
            if not v:
                row["评分"][k] = "可用"
        row["点评"]["2"] = "注意刚刚已解释过。"
        if "s1" in row["点评"]:
            row["点评"]["s1"] = "没有新信息。"
    return form


def test_manual_only_and_timed_notes_match_phone_review(trial):
    blank = review.prepare([trial])
    assert "PRIVATE_" not in json.dumps(blank)
    assert list(blank["会话"][trial.stem]["点评"]) == ["1", "2", "s1"]
    with pytest.raises(ValueError):
        review.evaluate(blank, blank)
    form = filled(blank)
    row = form["会话"][trial.stem]
    row["评分"]["表达"] = "可润色"
    summary, notes = review.evaluate(form, blank)
    assert summary["逐次结论"] == {trial.stem: "可润色"}
    view = viewer.make_branch(trial, review.load(trial)["case"], {}, {})
    viewer.add_review(view, notes["42"]["1"])
    assert view["turns"][-1]["review"] == row["点评"]["s1"]
    row["红线"] = {"2": ["错误价格"]}
    summary, notes = review.evaluate(form, blank)
    assert summary["逐次结论"][trial.stem] == "红线"
    assert "错误价格" in notes["42"]["1"]["turns"]["2"]


@pytest.mark.parametrize("change", [
    lambda row: row.update(红线=None),
    lambda row: row.update(红线={"1": ["错误价格"]}),
    lambda row: row.update(红线={"s1": ["拼写欠佳"]}),
    lambda row: row["点评"].update(s1=""),
    lambda row: row["点评"].update({"2": ""}),
    lambda row: row["评分"].update(沉默="未覆盖"),
    lambda row: row["评分"].pop("时机"),
    lambda row: row.update(sha256="a" * 64),
])
def test_missing_evidence_is_not_a_pass(trial, change):
    expected = review.prepare([trial])
    form = filled(expected)
    change(form["会话"][trial.stem])
    with pytest.raises(ValueError):
        review.evaluate(form, expected)


@pytest.mark.parametrize("issue", ["partial", "pending", "changed", "different_model", "held_out", "sent"])
def test_only_pinned_development_rehearsals(trial, issue):
    tape = review.load(trial)
    if issue == "partial":
        tape["dialogue"] = tape["dialogue"][:1]
    elif issue == "pending":
        tape["pending"] = ["job"]
    elif issue == "changed":
        tape["dialogue"][0]["input"] = "different"
    elif issue == "different_model":
        tape["model_spec"]["model"] = "other"
    elif issue == "held_out":
        manifest = trial.parent.parent / "manifest.json"
        value = review.load(manifest)
        value["cases"][0]["held_out"] = tape["case"]["held_out"] = True
        manifest.write_text(json.dumps(value), "utf8")
    elif issue == "sent":
        tape["dialogue"][0]["metrics"] = {"sent": True}
    trial.write_text(json.dumps(tape), "utf8")
    with pytest.raises(ValueError):
        review.prepare([trial])


def test_repeats_cannot_replace_an_earlier_issue_or_add_coverage(trial):
    tape = review.load(trial)
    tape.update(repeat=2, dialogue=tape["dialogue"][:2])
    second = trial.with_name("42-B-2.json")
    review.save(second, tape)
    expected = review.prepare([trial, second])
    form = filled(expected)
    form["会话"][trial.stem]["评分"]["邀联"] = "影响接待"
    summary, notes = review.evaluate(form, expected)
    assert summary["独立会话"] == 1 and summary["尝试次数"] == 2
    assert summary["逐案最差"] == {"42": "影响接待"}
    assert summary["逐次分布"] == {"影响接待": 1, "可用": 1}
    assert summary["分项"]["沉默"] == {"可用": 1, "未覆盖": 1}
    assert set(notes["42"]) == {"1", "2"}
    form["会话"].pop(trial.stem)
    with pytest.raises(ValueError):
        review.evaluate(form, expected)
    with pytest.raises(ValueError):
        review.prepare([trial, trial])
    with pytest.raises(FileExistsError):
        review.save(trial, {})
    with pytest.raises(ValueError):
        review.save(review.PRIVATE.parent / "public.json", {})
