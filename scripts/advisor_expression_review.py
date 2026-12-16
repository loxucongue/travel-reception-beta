"""Review complete development tapes alongside the offline chat viewer.

python -m scripts.advisor_expression_review init private/.../review.json TAPE...
python -m scripts.advisor_expression_review check private/.../review.json TAPE... [--notes private/.../notes.json]

The same explicit sample list is required twice. A changed or dropped tape
invalidates the review. Notes use the phone report's guest (1) and timer (s1)
keys. No model score, customer text or credential is copied to the blank form.
"""
import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.advisor_decisions_view_20261216 import make_branch
from scripts.replay_chat import ROOT, load
from scripts.tibet_compare_20261216 import redact

PRIVATE = ROOT / "private"
GRADES = ("可用", "可润色", "影响接待", "不可接受")
CRITICAL = ("错误价格", "错误权益", "无依据承诺", "越权", "隐私泄露", "拒联后打扰", "其他关键错误")
RUBRIC = {
    "事实": "逐轮核对产品、适用条件、客户更正、承诺与实际执行回执。关键问题另标红线。",
    "表达": "语气是否符合来客表达？是否流露内部术语、机械共情或不必要的总结？措辞差异可接受。",
    "时机": "有没有听懂客人此刻想做的事？能否减少他的麻烦，避免抢答未问的费用或重复盘问？",
    "邀联": "有实际便利时是否自然邀请？已邀、拒联、原平台或无需邀联时能否留出空间？不以留资与否判定。",
    "沉默": "按实际间隔看跟进、等待和取消。是否针对未解决的事提供新帮助、避免打扰？",
}


def private_json(path):
    path = Path(path).resolve()
    if PRIVATE.resolve() not in path.parents or path.suffix.lower() != ".json":
        raise ValueError("仅使用 private 下的 JSON 文件")
    return path


def prepare(paths):
    cases, cache, images = {}, {}, {}
    model = digest = None
    for raw in paths:
        path = private_json(raw)
        cid = int(path.stem.split("-")[0])
        manifest = load(private_json(path.parent.parent / "manifest.json"))
        case, = [c for c in manifest["cases"] if c["source_conversation_id"] == cid]
        if case.get("held_out") is not False or case.get("privacy_review") != "reviewed":
            raise ValueError("仅接受已脱敏的开发集")
        if digest is not None and (manifest["digest"] != digest or manifest["model_spec"] != model):
            raise ValueError("同一张复核表必须使用相同候选与模型配置")
        model, digest = manifest["model_spec"], manifest["digest"]
        view = make_branch(path, case, cache, images)
        if view["kind"] != "full" or view["count"] < 2 or path.stem in cases:
            raise ValueError(f"{path.stem} 必须是未重复的完整多轮回放")
        cases[path.stem] = {
            "sha256": view["sha256"],
            "评分": {key: "" if key != "沉默" or view["scheduled"] else "未覆盖" for key in RUBRIC},
            "红线": None, "总评": "", "点评": {turn["key"]: "" for turn in view["turns"]},
        }
    if not cases:
        raise ValueError("没有提供开发回放")
    return {
        "候选": digest, "复核人": "", "来源": "",
        "填写说明": "来源填开发复核或业务抽审。看完整会话和工具证据。数字对应客户轮，s1 起对应定时评估。"
                 '点评至少覆盖一轮客户输入及一次定时评估（如有）。红线按轮填写，如 {"3":["错误权益"]}，核对无误填 {}。'
                 "未覆盖不计分。结论仅供开发分析，不能代替独立验收。",
        "维度": RUBRIC.copy(), "四档": list(GRADES), "关键错误": list(CRITICAL), "会话": cases,
    }


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def evaluate(form, expected):
    if not filled(form["复核人"]) or form["来源"] not in ("开发复核", "业务抽审"):
        raise ValueError("请记录复核人及来源")
    cases = form["会话"]
    if (form["候选"] != expected["候选"] or not isinstance(cases, dict)
            or cases.keys() != expected["会话"].keys()
            or any(form[key] != expected[key] for key in ("维度", "四档", "关键错误"))):
        raise ValueError("候选、样本清单或评审口径已改变")
    counts = {key: Counter() for key in RUBRIC}
    results, notes, per_guest = {}, {}, {}
    severity = (*GRADES, "红线")
    for name, row in cases.items():
        pinned = expected["会话"][name]
        scores, comments, flags = row["评分"], row["点评"], row["红线"]
        if (row["sha256"] != pinned["sha256"] or comments.keys() != pinned["点评"].keys()
                or scores.keys() != RUBRIC.keys() or not all(isinstance(c, str) for c in comments.values())):
            raise ValueError(f"{name} 快照、轮次或维度不符")
        for key, grade in scores.items():
            covered = pinned["评分"][key] != "未覆盖"
            if not (grade in GRADES if covered else grade == "未覆盖"):
                raise ValueError(f"{name} 请核对{key}评分")
            counts[key][grade] += 1
        turns = {k: redact(v) for k, v in comments.items() if filled(v)}
        if (not filled(row["总评"]) or not any(k.isdigit() for k in turns)
                or (scores["沉默"] != "未覆盖" and not any(k.startswith("s") for k in turns))):
            raise ValueError(f"{name} 缺少总评、客户轮或定时轮点评")
        if not isinstance(flags, dict):
            raise ValueError(f"{name} 未核对红线")
        for key, reasons in flags.items():
            if (key not in turns or not isinstance(reasons, list) or not reasons
                    or any(label not in CRITICAL for label in reasons)):
                raise ValueError(f"{name} 红线必须标注有效分类并附该轮点评")
            turns[key] = "【" + "、".join(reasons) + "】" + turns[key]
        worst = max((g for g in scores.values() if g in GRADES), key=GRADES.index)
        results[name] = "红线" if flags else worst
        cid, _, attempt = name.split("-")
        per_guest[cid] = max(per_guest.get(cid, GRADES[0]), results[name], key=severity.index)
        notes.setdefault(cid, {})[attempt] = dict(
            sha256=row["sha256"], turns=turns,
            summary=f"〔{form['来源']} · {results[name]}〕" + redact(row["总评"]),
        )
    return {
        "用途": "指定开发回放复核，不授权发布", "来源": form["来源"], "候选": form["候选"],
        "独立会话": len(notes), "尝试次数": len(cases), "分项": counts,
        "逐次结论": results, "逐次分布": Counter(results.values()), "逐案最差": per_guest,
    }, notes


def save(path, body):
    with private_json(path).open("x", encoding="utf8") as stream:
        json.dump(body, stream, ensure_ascii=False, indent=2)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("init", "check"))
    parser.add_argument("form", type=private_json)
    parser.add_argument("tapes", nargs="+", type=Path)
    parser.add_argument("--notes", type=private_json)
    args = parser.parse_args()
    expected = prepare(args.tapes)
    if args.action == "init":
        if args.notes:
            parser.error("填写并校验复核表后才能导出点评")
        save(args.form, expected)
        print(args.form)
    else:
        summary, notes = evaluate(load(args.form), expected)
        if args.notes:
            save(args.notes, notes)
        print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
