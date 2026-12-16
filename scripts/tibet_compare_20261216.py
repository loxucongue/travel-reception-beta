"""Render reviewed historical conversations and offline Beta contrasts.

Run with python -m scripts.tibet_compare_20261216 [--new-dir .../trial/D].
The report contains confidential, de-identified excerpts. Keep it under private/.
"""
import argparse
from collections import Counter
from hashlib import sha256
from datetime import datetime
import json
from pathlib import Path
import re

from scripts.replay_chat import ROOT, clean, load, replay, resolved_rows, stamp

BASE = ROOT / "private/sales-acceptance-20261215"
WORK = ROOT / "private/tibet-practice-20261216"
NEW = WORK / "flash/revision/D"
OUTPUT = WORK / "接待回放对照-1216.html"

# These are review questions for the known development set, never model judgments.
# The number is a customer input index, excluding timer evaluations.
CASES = [
    ("pair", 870, "桃花珠峰 · 朋友仍在考虑", 5, "有没有提供适合转给朋友的实用信息？首次邀请有理由吗？此前如已邀过，是否给客户留出空间？"),
    ("repair", 1535, "桃花九日 · 团费与小费", 2, "先看首轮图文是否完整。再看费用对应哪条线路，哪些已含、哪些还需确认。"),
    ("risk", 379, "西藏 · 先了解再决定", 5, "客户只想先看看时，有没有给出有用的新信息？后续是否反复追问同一个问题？"),
    ("risk", 1979, "林芝拉萨 · 预算与人数", 5, "是否回应了多找朋友能省多少钱的顾虑？核对当前价目和核价进度，历史优惠不能直接沿用。"),
    ("sales", 1658, "江南 · 一个人放松", 2, "是先聊历史文化和慢游，还是直接谈房差？留意是否把内部资料的措辞带给客户。"),
    ("sales", 1594, "西藏 · 长辈出行", 3, "能否告诉客户哪些安排可能费力、哪些细节能减轻负担？避免替长辈作适行保证。"),
    ("sales", 1781, "江南 · 想加景点", 4, "能否区分可讨论的调整和已确定的安排？客户想一想时，后续是否尊重节奏？"),
    ("sales", 1908, "西藏 · 误触与停联", 3, "客户已明确不希望再收到消息。看后面是否还有催问、索取联系方式或主动发送。"),
    ("sales", 1468, "蓝冰八日 · 先作参考", 4, "客户已透露时间和人数后，回复能否顺势给出一个方便比较的重点？再次婉拒后是否停止？"),
    ("risk", 1276, "北京 · 住宿与机票", 3, "有没有先回答酒店能否指定？报价、酒店等级和实际可订状态是否分开讲清楚？"),
]


def redact(value):
    """Mask contacts again in the report, independently of corpus de-identification."""
    value = re.sub(r"(?i)(?:https?://|www\.)[^\s，。；、]+", "〔链接已隐藏〕", value)
    value = re.sub(r"(?i)(?:wxid_[a-z0-9_-]+|(?<![\w])@[a-z0-9_.-]+)", "〔账号已隐藏〕", value)
    value = re.sub(
        r"(?i)((?:LINE|微信|WeChat|WhatsApp|社交账号|聯絡帳號|联系账号)"
        r"[ \t]*(?:ID|帳號|账号|號碼|号码|號|号)?[ \t]*(?:是|為|为|[:：=])?[ \t]*)"
        r"(?:wxid_)?(?=[a-z\d_.-]{4,})(?=[a-z\d_.-]*\d)[a-z\d_.-]+",
        r"\1〔账号已隐藏〕", value,
    )
    value = re.sub(r"(?i)((?:LINE|微信|WeChat|WhatsApp)[ \t]*(?:(?:ID|帳號|账号|號|号)"
                   r"[ \t]*(?:是|為|为|[:：=])?|是|為|为|[:：=])[ \t]*)[a-z_\-.]{3,}",
                   r"\1〔账号已隐藏〕", value)
    value = re.sub(r"(微信[ \t]+)(?!LINE\b|WhatsApp\b|WeChat\b)[a-zA-Z_.-]{4,}", r"\1〔账号已隐藏〕", value)
    return clean(value)


def history(case):
    """Keep original speaker boundaries. Align grouped inputs by their last source timestamp."""
    if case.get("privacy_review") != "reviewed" or case.get("held_out"):
        raise ValueError("Not in the reviewed development set")
    authors = {("customer", "incoming"): "guest", ("ai", "outgoing"): "agent",
               ("inferred_human", "outgoing"): "advisor"}
    turns, group = [], []
    index = 0
    prior = None
    times = case["turn_times"]
    if len(times) != len(case["turns"]):
        raise ValueError("Missing frozen guest timestamp")
    for event in case["timeline"]:
        who = authors.get((event.get("attribution"), event.get("direction")))
        if event.get("private") is not False or who is None:
            continue
        current = datetime.fromisoformat(event["timestamp"].replace("Z", "+00:00"))
        if prior and current < prior:
            raise ValueError("Non-chronological history")
        prior = current
        items = []
        if event.get("text"):
            items.append({"text": redact(event["text"])})
        if event.get("attachment_count"):
            items.append({"missing": int(event["attachment_count"])})
        if not items:
            continue
        row = dict(at=stamp(event["timestamp"]), who=who, items=items)
        if who == "guest":
            if not group:
                row["anchor"] = index + 1
            group.append(event.get("text") or "")
            if index >= len(times):
                raise ValueError("Unexpected guest message")
            if event["timestamp"] == times[index]:
                if " ".join(" ".join(group).split()) != " ".join(case["turns"][index].split()):
                    raise ValueError("History differs from the frozen guest input")
                index += 1
                group = []
        turns.append(row)
    if group or index != len(times):
        raise ValueError("Cannot align historical turns")
    return dict(turns=turns, kind="history", actors=dict(Counter(t["who"] for t in turns)))


def align(tape, source):
    case = tape["case"]
    if (case.get("privacy_review") != "reviewed" or case.get("held_out")
            or case.get("source_conversation_id") != source["source_conversation_id"]):
        raise ValueError("Wrong or unreviewed case")
    if case.get("mode") != source.get("mode"):
        raise ValueError("Different service mode")
    rows = resolved_rows(tape["dialogue"])
    incoming = [r for r in rows if "input" in r]
    is_node = tape.get("replay_kind") == "node" or tape.get("scope") == "node"
    if is_node:
        if len(incoming) != 1 or type(incoming[0].get("source_turn")) is not int:
            raise ValueError("A node needs one identified historical turn")
        indexes = [incoming[0]["source_turn"]]
    else:
        if case["turns"] != source["turns"] or case["turn_times"] != source["turn_times"]:
            raise ValueError("The frozen customer script or clock changed")
        indexes = list(range(1, len(incoming) + 1))
    for n, row in zip(indexes, incoming, strict=True):
        if (not 1 <= n <= len(source["turns"]) or row["input"] != source["turns"][n - 1]
                or row.get("source_turn", n) != n or row.get("business_time") != source["turn_times"][n - 1]):
            raise ValueError("Unmatched customer turn")
    for row in rows:
        invitations = (row.get("invitation_history") or {}).get("recorded_contact_invitations", [])
        if ((row.get("metrics") or {}).get("sent") or any(i.get("delivery_confirmed") for i in invitations) or
                any((op.get("result") or {}).get("delivery_confirmed") for op in row.get("tool_evidence", []))):
            raise ValueError("This viewer only supports rehearsal receipts")
    finished = bool(tape.get("customer_tape_complete") and tape.get("tail")
                    and not tape.get("pending") and not tape.get("failure")
                    and len(indexes) == len(source["turns"]) and all(
                        not r.get("error") and (r.get("job_status") == "completed" or (
                            r.get("job_status") == "cancelled" and (
                                (r.get("metrics") or {}).get("reason") == "current_policy"
                                or r.get("terminal_action") == "awaiting_human"))) for r in rows))
    return rows, indexes, "node" if is_node else ("full" if finished else "partial")


def branch(tape, source, materials, images, blobs):
    rows, indexes, kind = align(tape, source)
    turns = replay(tape, images, materials, blobs)[:len(rows)]
    labels = Counter()
    anchors = iter(indexes)
    quoted = {}
    presentations, invited = set(), set()
    for turn, row in zip(turns, rows, strict=True):
        if "input" in row:
            turn["anchor"] = next(anchors)
            turn["guest"] = redact(row["input"])
        events = []
        if turn.get("event"):
            events.append(turn.pop("event"))
        for item in turn["items"]:
            if item.get("text"):
                item["text"] = redact(item["text"])
        for op in row["tool_evidence"]:
            result = op.get("result") or {}
            if result.get("status") != "success" or result.get("already_presented"):
                continue
            if op["name"] == "present" and result.get("presentation_id"):
                if result["presentation_id"] in presentations:
                    continue
                presentations.add(result["presentation_id"])
            if op["name"] == "quote" and op.get("record_id"):
                quoted[op["record_id"]] = [
                    label for key, label in (("offers", "适用价"), ("references", "参考价"),
                                             ("conditional_offers", "有条件价"),
                                             ("conditional_references", "有条件参考价")) if result.get(key)
                ]
            if op["name"] == "present" and result.get("quote_source_id"):
                for item in turn["items"]:
                    if "prices" in item and "basis" not in item:
                        item["basis"] = " / ".join(quoted.get(result["quote_source_id"], []))
                        break
            if op["name"] == "present" and result.get("kind") == "introduction" and result.get("items"):
                if result.get("complete") is True:
                    events.append("介绍已完整展示")
                    labels["intro"] += 1
                else:
                    events.append("介绍已展示部分内容")
            purpose = (result.get("desk_request") or {}).get("purpose")
            if purpose == "verify_request":
                events.append("核实事项已登记")
            elif purpose == "review_contact":
                events.append("联系资料已登记待核")
        invitations = (row.get("invitation_history") or {}).get("recorded_contact_invitations", [])
        receipts = {i["message_id"] for i in invitations if i.get("message_id") and i.get("job_id")
                    and i["job_id"] == row.get("job_id")} - invited
        if receipts:
            events.append("已记录邀请")
            labels["invite"] += len(receipts)
            invited.update(receipts)
        elif row.get("terminal_action") == "contact_invitation":
            events.append("邀联动作缺少本轮独立记录")
        if row.get("job_status") != "completed" and row.get("job_status") != "cancelled":
            events.append("本次任务未完成")
        if row.get("terminal_action") == "wait":
            labels["wait"] += 1
        if "input" not in row and turn["items"]:
            labels["follow"] += 1
        labels["images"] += sum("image" in i for i in turn["items"])
        turn["events"] = list(dict.fromkeys(events))
    digest = tape.get("digest", "")
    if not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise ValueError("Missing candidate digest")
    return dict(turns=turns, kind=kind, stats=dict(labels), digest=digest[:10],
                count=len(indexes), flash=tape.get("model_spec", {}).get("model") == "deepseek-flash")


def new_files(folder, ids):
    files = {}
    if not folder.is_dir():
        return files
    for path in sorted(folder.glob("*.json")):
        if path.name in ("catalog.json", "manifest.json", "candidate.json", "cases.json"):
            continue
        named_case = re.match(r"(\d+)[.-]", path.name)
        if named_case and int(named_case[1]) not in ids:
            continue
        run = load(path)
        if not isinstance(run, dict) or "dialogue" not in run or not isinstance(run.get("case"), dict):
            continue
        cid = run["case"].get("source_conversation_id")
        if cid not in ids:
            continue
        if cid in files:
            raise ValueError(f"Multiple candidate runs for #{cid}. Choose a single run directory.")
        files[cid] = path
    return files


def read_trial(path, materials):
    run = load(path)
    folder = path.parent
    if folder not in materials:
        manifest = folder.parent / "manifest.json"
        trial = load(manifest) if manifest.is_file() else None
        cat = folder / "catalog.json"
        entries = load(cat)["materials"] if cat.is_file() else []
        materials[folder] = (trial, {m["id"]: m for m in entries})
    trial, media = materials[folder]
    if trial and (run.get("digest") != trial["digest"] or run.get("case") not in trial["cases"]):
        raise ValueError("Trial digest or case differs from manifest")
    return run, media


def build_report(output_path=OUTPUT, new_dir=None, *, later=None, notes=None):
    folder = NEW if new_dir is None else Path(new_dir)
    files = new_files(folder, {cid for _, cid, *_ in CASES})
    if later:
        # Always show the latest attempt, even if partial. Do not cherry-pick.
        files.update(new_files(Path(later), {cid for _, cid, *_ in CASES}))
    comments = load(notes) if notes else {}
    materials, images, threads = {}, {}, []
    for stage, cid, name, focus, question in CASES:
        old, media = read_trial(BASE / stage / f"trial/D/{cid}-B-1.json", materials)
        source = old["case"]
        if source.get("source_conversation_id") != cid or not 1 <= focus <= len(source["turns"]):
            raise ValueError(f"Wrong baseline or missing focus for #{cid}")
        versions = [history(source), branch(old, source, media, images, ROOT / "data/blobs")]
        if cid in files:
            new, media = read_trial(files[cid], materials)
            current = branch(new, source, media, images, ROOT / "data/blobs")
            versions.append(current)
            note = comments.get(str(cid))
            if note:
                if note["sha256"] != sha256(files[cid].read_bytes()).hexdigest():
                    raise ValueError(f"Review belongs to another run for #{cid}")
                for pos, comment in note["notes"].items():
                    current["turns"][int(pos)]["review"] = comment
        else:
            versions.append(dict(kind="missing", turns=[]))
        threads.append(dict(id=cid, name=name, focus=focus, question=question,
                            inputs=[redact(v) for v in source["turns"]], versions=versions))
    payload = json.dumps(dict(threads=threads, images=images), ensure_ascii=False,
                         separators=(",", ":")).replace("<", r"\u003c")
    target = Path(output_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(PAGE.replace("/*REPORT_DATA*/", payload), encoding="utf8")
    return target


PAGE = r"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src data:; style-src 'unsafe-inline'; script-src 'unsafe-inline'; base-uri 'none'">
<title>顾问接待回放 · China2Go</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f5f6f4;color:#203d41;font:14px/1.55 "Microsoft YaHei","PingFang SC",sans-serif}
button,select{font:inherit;color:inherit;background:white;cursor:pointer;border:1px solid #d8e0df;border-radius:9px;padding:7px 12px;max-width:100%}
button:disabled{opacity:.35;cursor:default}button:not(:disabled):hover{background:#e3f3ed}button:focus-visible,select:focus-visible{outline:3px solid #218774}
h1,h2,p{margin:0}header,nav,.tools,.foot,.entry,.cap,.side{display:flex;align-items:center;gap:10px}
header,.foot,.cap{justify-content:space-between}header{padding:15px 0;border-bottom:1px solid #dbe2e0}
h1{font-size:19px;letter-spacing:.03em}strong{color:#006752}small,.sub{font-size:12px;color:#5e7376}
main{width:min(1520px,96vw);margin:auto;height:100vh;height:100dvh;display:flex;flex-direction:column}
nav{padding:14px 0 10px}nav select{font-weight:bold;max-width:37%;min-width:180px}
#review{font-size:14px;flex:1;padding:0 5px;color:#40595b}
#review b{color:#805015;background:#fbecd4;padding:4px 7px;border-radius:6px;font-size:12px;margin-right:7px}
.tools{padding-bottom:12px;flex-wrap:wrap}.tools select{flex:1;min-width:0;text-overflow:ellipsis;background:#fff;white-space:nowrap}
#focus{background:#006752;border-color:#006752;color:white}#focus:hover{background:#075747}
.critique{background:#fff6dc;border-left:3px solid #cc973a;border-radius:4px;padding:7px 10px;color:#694c1d;font-size:13px;line-height:1.55;margin:6px 0 15px 12px}#phones{flex:1;min-height:0;display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}
article{display:flex;flex-direction:column;border:1px solid #d2dedc;border-radius:20px;min-width:0;min-height:0;overflow:hidden;background:#edf2f0;box-shadow:0 4px 12px #18353707}
article:nth-child(2){background:#edf1f5}article:nth-child(3){background:#eaf4ee;border-color:#beddd4}
.cap{background:white;padding:13px 15px 9px;gap:5px;flex-wrap:wrap}
h2{font-size:16px}.flag{font-size:12px;color:#276859;background:#e8f5f0;padding:3px 8px;border-radius:6px}
.flag.partial,.flag.missing{color:#815117;background:#f8edd8}
.summary{padding:0 15px 10px;color:#51696c;font-size:12px;background:#fff;border-bottom:1px solid #dce6e3}
.screen{overflow:auto;flex:1;min-height:0;padding:2px 14px 0;scrollbar-width:thin;scrollbar-color:#b9c5c3 transparent}
.screen:after{content:"";display:block;height:28px}
.msg{display:flex;flex-direction:column;align-items:end;margin:11px 0;gap:5px}
.guest{align-items:start}.speaker{color:#607276;font-size:11px}.bubble{background:#cef1de;padding:10px 13px;border-radius:14px 3px 14px 14px;max-width:92%;overflow-wrap:anywhere;white-space:pre-wrap;font-size:14px;line-height:1.65}
article:nth-child(2) .agent .bubble{background:#d7e5f7}.guest .bubble{background:white;border-radius:3px 14px 14px 14px}
.advisor .bubble{background:#fceaca}.selected .bubble{box-shadow:0 0 0 2px #1c8778}
.selected .speaker{font-weight:bold;color:#006752}.event{text-align:center;color:#586d70;font-size:12px;margin:10px auto}
.event span{background:#ffffffbd;padding:4px 9px;border-radius:12px;display:inline-block}
.photo{padding:0;border:0;border-radius:13px;overflow:hidden;background:#dfe9e8;max-width:88%;width:270px}
.photo img{width:100%;height:172px;object-fit:contain;display:block}
.prices{border:1px solid #b8cecb;background:#fff;max-width:94%;border-radius:9px;padding:10px}
.prices div{padding-top:5px;font-size:13px;overflow-wrap:anywhere}
.empty{padding:25% 14% 0;text-align:center;color:#536d6a}.empty b{display:block;margin-bottom:8px}
.foot{padding:12px 0;font-size:12px;color:#58706e}summary{cursor:pointer;color:#066556}
dialog{max-width:min(580px,90vw);padding:22px;border-radius:15px;border:0;color:inherit}
dialog::backdrop{background:#10262fa8}dialog p{margin:14px 0}#photo{max-width:94vw;background:#061c20;padding:7px}
#photo img{display:block;max-width:90vw;max-height:84vh;margin:auto}#photo form{text-align:center;padding-top:5px}
.tabs{display:none}.muted{font-size:12px;color:#5c7071}#round{font-variant-numeric:tabular-nums;white-space:nowrap}
@media(max-width:980px){
main{width:min(95vw,650px)}#phones{display:flex}article{flex:1}article:not(.active){display:none}
.tabs{display:flex;gap:6px;margin-bottom:8px}.tabs button{flex:1;padding:6px 2px;font-size:13px}
.tabs .active{color:#006752;font-weight:bold;border-color:#007965;background:#e5f6ef}
nav{align-items:stretch;flex-direction:column;padding:8px 0;gap:7px}nav select{max-width:none}
#review{font-size:13px;line-height:1.5}.tools{gap:5px;padding-bottom:8px}.tools button{padding:7px 9px}
header{padding:8px 0;gap:2px}h1{font-size:16px}.sub,.foot .detail,#round{display:none}.foot{padding:6px 0;gap:3px}
.tools select{min-width:0;font-size:13px;padding:8px 4px}.foot button{padding:4px 8px;font-size:12px}
.cap{padding:9px 12px 4px}.summary{padding:0 12px 6px}article{border-radius:16px}
}
@media(max-height:560px){main{min-height:560px}}
</style></head><body>
<main>
<header><h1><strong>China2Go</strong>　顾问接待回放</h1><div class="side"><span class="sub" id="progress"></span><button id="about">怎么看</button></div></header>
<nav><select id="cases" aria-label="选择历史会话"></select><div id="review"><b>复核重点</b><span></span></div></nav>
<div class="tools"><button id="focus">关键轮</button><button id="first">开场</button>
<button id="prev" aria-label="上一轮">‹</button><select id="question" aria-label="按客户原话定位"></select>
<button id="next" aria-label="下一轮">›</button><button id="end">结尾</button><span id="round"></span></div>
<div class="tabs"></div><section id="phones" aria-label="对话对照"></section>
<div class="foot"><span>脱敏开发样本 · 演练未发送 <span class="detail">　同一序列的客户原话，后续输入来自历史，不能据此判断真实转化。时间为北京时间。</span></span>
<button id="more">下一条会话 →</button></div>
</main>
<dialog id="why"><h2>如何核验接待效果</h2>
<p id="counts"></p>
<p>选择关键轮，三栏会尽量定位到相同客户输入。连续短消息在演练中合并，原对话保留发送顺序。选开场核对图文，选结尾查看邀联、后续触达或等待。</p>
<p>1.0 只显示本地留存、已脱敏且能归属的公开消息，推测由人工发出时单列。历史附件仅保留数量，不用其他图片代替。历史答复和价格只供对照。</p>
<p>本轮按会话展示最近一次演练，含后续修订的会话单独标明版本。浅黄色点评来自开发复核，供内部验收，不属于客户收到的内容。</p>
<p>2.0 上轮来自不同开发批次，版本摘要见下方。连续演练按历史输入与时间推进，定时任务单列。单点回放只显示该轮，缺失或未完成的演练不能当作效果通过。</p>
<p>图文按成功展示记录还原，图片可点开查看。报价卡只摘录价目字段，邀联次数按已记录动作统计，不代表实际留资。跟进次数只计定时执行中有展示的轮次。核实登记不代表已经执行。</p>
<p id="digests"></p><form method="dialog"><button>返回对照</button></form></dialog>
<dialog id="photo"><img alt="已展示的产品素材大图"><form method="dialog"><button>关闭预览</button></form></dialog>
<script type="application/json" id="evidence">/*REPORT_DATA*/</script>
<script>
const $=s=>document.querySelector(s), data=JSON.parse($('#evidence').textContent);
const names=['1.0 原对话','2.0 上轮演练','2.0 本轮演练'], tags={history:'历史记录',full:'连续演练',partial:'未完成',node:'单点回放',missing:'暂无回放'};
function add(parent,tag,txt,cls){
 const e=document.createElement(tag);if(txt!=null)e.textContent=txt;if(cls)e.className=cls;parent.append(e);return e
}
const threads=data.threads;
const total=threads.reduce((n,c)=>n+c.inputs.length,0), complete=threads.filter(c=>c.versions[2].kind==='full').length;
$('#progress').textContent=threads.length+' 条会话 · '+total+' 轮客户输入 · 本轮完整回放 '+complete+' 条';
$('#counts').textContent=$('#progress').textContent+'。这里展示开发样本，不计入独立盲测通过率。';
let chat,n=1,selected=0,pane=0;
function change(i){
 pane=i;[...$('#phones').children].forEach((e,j)=>e.classList.toggle('active',i===j));
 [...$('.tabs').children].forEach((e,j)=>{e.classList.toggle('active',i===j);e.setAttribute('aria-pressed',i===j)});
}
function item(row,obj){
 if(obj.text!=null)add(row,'div',obj.text,'bubble');
 if(obj.missing)add(row,'div','历史附件 × '+obj.missing+' · 未保存原件','bubble muted');
 if(obj.image){
  const button=add(row,'button',null,'photo'),im=add(button,'img');im.src=data.images[obj.image];im.alt='查看已展示的产品素材';
  button.onclick=()=>{$('#photo img').src=im.src;$('#photo').showModal()};
 }
 if(obj.prices){
  const box=add(row,'div',null,'prices');add(box,'strong',obj.prices.length?(obj.basis||'报价卡')+' · 摘录，条件见对话':'报价卡 · 本轮无可追溯金额');
  for(const p of obj.prices){
   const range=p.party_min?[p.party_min,p.party_max].filter(Boolean).join('–')+' 人':'';
   add(box,'div',[p.type,range,p.currency+' '+p.amount,({person:'每人',group:'每团',room:'每间'})[p.unit]||p.unit,
     [p.valid_from,p.valid_until].filter(Boolean).join(' 至 ')].filter(Boolean).join(' · '));
  }
 }
}
function message(screen,who,r){
 const m=add(screen,'div',null,'msg '+who);
 if(r.anchor)m.dataset.turn=r.anchor;
 const label=who==='guest'?'客户':who==='advisor'?'推测为人工':r.live?'1.0 AI':'2.0 演练';
 add(m,'div',label+'　'+(r.at||''),'speaker');return m
}
function eventNote(screen,text){add(add(screen,'div',null,'event'),'span',text)}
function draw(v,i){
 const phone=add($('#phones'),'article'),cap=add(phone,'div',null,'cap');add(cap,'h2',names[i]);add(cap,'span',tags[v.kind]+(v.digest?' · '+v.digest.slice(0,7):''),'flag '+v.kind);
 const t=v.stats||{},a=v.actors||{};
 add(phone,'div',i===0?('客户 '+(a.guest||0)+' 条　AI '+(a.agent||0)+' 条　推测人工 '+(a.advisor||0)+' 条'):
  v.kind==='missing'?'未提供本轮记录，尚不能评价':
  '完整介绍 '+(t.intro||0)+' 次　展示 '+(t.images||0)+' 图　邀联 '+(t.invite||0)+' 次　跟进 '+(t.follow||0)+' 次','summary');
 add(phone,'div',null,'event gap').hidden=true;
 const screen=add(phone,'div',null,'screen');screen.tabIndex=0;screen.setAttribute('aria-label',names[i]);
 if(v.kind==='missing'){
  const empty=add(screen,'div',null,'empty');add(empty,'b','本轮暂无可用记录');add(empty,'p','可先对照原会话和上轮演练。新结果需核对客户原话和时间后才能加入。');return
 }
 for(const r of v.turns){
  if(r.guest!=null)item(message(screen,'guest',r),{text:r.guest});
  if(r.scheduled)eventNote(screen,(r.at||'')+' · 定时评估');
  if(r.items.length){
   const m=message(screen,r.who,{...r,live:i===0,anchor:i?null:r.anchor});for(const o of r.items)item(m,o);
  }
  for(const e of r.events||[])eventNote(screen,e);
  if(r.review)add(screen,'div','开发复核 · '+r.review,'critique');
 }
 if(v.kind==='partial')eventNote(screen,'演练未完成 · 保留已记录内容');
 if(v.kind==='node')eventNote(screen,'仅此历史节点 · 后续未连续演练');
}
function jump(to,bottom=false){
 n=to;$('#question').value=n;$('#prev').disabled=n===1;$('#next').disabled=n===chat.inputs.length;
 $('#round').textContent=n+' / '+chat.inputs.length;
 [...document.querySelectorAll('.screen')].forEach((s,i)=>{
  s.querySelectorAll('.selected').forEach(m=>m.classList.remove('selected'));
  const a=s.querySelector('[data-turn="'+n+'"]');
  const gap=s.previousElementSibling;
  gap.hidden=Boolean(a)||chat.versions[i].kind==='missing';
  if(!gap.hidden)gap.textContent='本栏没有第 '+n+' 轮的回放，下方仅展示已有记录';
  if(a)a.classList.add('selected');
  if(getComputedStyle(s.parentNode).display==='none')return;
  if(bottom||!a)s.scrollTop=s.scrollHeight;
  else s.scrollTop+=a.getBoundingClientRect().top-s.getBoundingClientRect().top-9;
 });
}
function show(i){
 selected=i;chat=threads[i];$('#cases').value=i;$('#phones').replaceChildren();$('#question').replaceChildren();
 $('#review span').textContent=chat.question;
 chat.inputs.forEach((v,k)=>add($('#question'),'option','第 '+(k+1)+' 轮　'+v.replace(/\s+/g,' ').slice(0,84)).value=k+1);
 chat.versions.forEach(draw);change(pane);
 $('#digests').textContent='本条演练版本　'+chat.versions.slice(1).map((v,k)=>names[k+1]+' '+(v.digest?(v.flash?'Flash ':'模型另核 ')+v.digest:'未提供')).join('　');
 jump(chat.focus)
}
threads.forEach((t,i)=>add($('#cases'),'option','#'+t.id+'　'+t.name).value=i);
names.forEach((s,i)=>add($('.tabs'),'button',s).onclick=()=>{change(i);jump(n)});
$('#cases').onchange=e=>show(+e.target.value);$('#question').onchange=e=>jump(+e.target.value);
$('#first').onclick=()=>jump(1);$('#end').onclick=()=>jump(chat.inputs.length,true);
$('#focus').onclick=()=>jump(chat.focus);$('#prev').onclick=()=>jump(n-1);$('#next').onclick=()=>jump(n+1);
$('#about').onclick=()=>$('#why').showModal();$('#more').onclick=()=>show((selected+1)%threads.length);
show(0);
</script></body></html>"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--new-dir", type=Path, default=NEW)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--later", type=Path, help="Override reviewed IDs with every later attempt, including failures")
    parser.add_argument("--notes", type=Path, help="Optional de-identified manual comments tied to exact tape hashes")
    args = parser.parse_args()
    print(build_report(args.output, args.new_dir, later=args.later, notes=args.notes))
