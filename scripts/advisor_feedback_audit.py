"""Read-only evidence index. Never import historical feedback into customer prompts."""
import argparse
from collections import Counter
from functools import lru_cache
from html import escape
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "docs/business-feedback-20261129/feedback-register.json"
INDEX = ROOT / "docs/flash-hardening-20261205/historical-feedback-coverage.json"
SEED = ROOT / "seed/advisor-feedback-20261216.json"
DEFAULT = ROOT / "private/advisor-transfer-20261216/candidate.json"
PRIOR = DEFAULT.parent / "initial-e05e8aab.json"
PRIOR_SHA = "e05e8aab76c2a57ce5655ceb4a9e4c15f546150ae95c027b5bedd82cb52f3f5f"
REVIEW_SHA = "13a9fdfacd23ca9844fb38888739fe26c0dd5e244d95842bb2824f6257249966"
SECOND = DEFAULT.parent / "second-1b1190be.json"
SECOND_SHA = "1b1190bee9793d416517fc7cbb71ced52af5a8e1af4fe422184a01534b27f68f"
OUTPUT = ROOT / "docs/advisor-feedback-20261216.html"
SOURCE_SHA = "63fe85c2118097879471a721058929c82bcb6e9077cb5d65a91d9041b0d37415"
IDS = [f"F{i:03d}" for i in range(1, 143)]
STATES = {
    "KEEP": "有直接依据", "PART": "部分支撑", "DATA": "缺现行资料",
    "ADAPT": "调整旧做法", "REVIEW": "口径待裁定", "LATER": "暂缓或缺产品", "NOTE": "仅作评价",
}
# A mechanism is not the same thing as an approved claim or a successful replay.
PATHS = {
    "intro": ("图文介绍", "advisor_context.introduction_choice", "introduction"),
    "photo": ("选图与说明", "advisor_context.additional_pictures", "followup_context"),
    "contact": ("自愿邀联", "communication.present_invitation", "advisor_coaching"),
    "price": ("价格适用", "catalog_service.quote", "reference_prices"),
    "reply": ("顾问答疑", "catalog_runtime.system_context", "advisor_decisions"),
    "fare": ("对客费用", "source_reply.fare_text", "quote_presentation"),
    "ask": ("追问节奏", "consultation.record_reply", "question_receipts"),
    "timer": ("触达时点", "followup_schedule.due_time", "followup_schedule"),
    "desk": ("进度与承诺", "consultation.work_context", "advisor_desk"),
    "discovery": ("需求发现", "catalog_service.search", "discovery_scope_feedback"),
    "guest": ("客户事件", "customer_events.receive_customer", "customer_events"),
    "role": ("顾问身份", "advisor_context.reply_origins", "advisor_supplement"),
    "cancel": ("失效任务", "followup_schedule.finish_turn", "customer_events"),
    "facts": ("产品事实", "catalog_service.read", "destination_fact_scope"),
    "room": ("房费说明", "source_reply.present_reply", "supplement_quotes"),
    "terms": ("服务边界", "advisor_context.public_service_limits", "advisor_decisions"),
    "human": ("人工接管", "human_control.operate", "human_control"),
    "calendar": ("团期范围", "operating_dates.reference_departures", "timing_check"),
    "regional": ("地区方法", "catalog_runtime.product_method_context", "product_method_context"),
    "learning": ("运营学习", "learning.compile_improvement", "catalog_learning"),
    "party": ("同行人数", "advisor_context.party_scope", "advisor_reply_boundaries"),
    "follow": ("沉默触达", "followup_context.review_exchange", "followup_context"),
    "stop": ("拒联与停发", "communication.followup_block_reason", "contact_added_policy"),
    "delivery": ("展示进度", "advisor_context.delivery_progress", "introduction_context"),
    "handoff": ("交接依据", "consultation.handoff_evidence", "advisor_reply_boundaries"),
    "timing": ("假期衔接", "timing_check.check_timing", "timing_check"),
    "language": ("语言表达", "source_reply.simplified", "source_language"),
    "compare": ("方案比较", "catalog_service.compare", "advisor_offer_focus"),
    "voice": ("市场表达", "catalog_runtime.prompt", "active_methods"),
    "planning": ("行程组合", "catalog_service.check_plan", "advisor_constraint_method"),
    "supplement": ("人工补充", "human_control.operate", "advisor_supplement"),
    "comm": ("联系状态", "communication.CommunicationUpdate", "communication"),
}


def read(path):
    return json.loads(path.read_text("utf-8"))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate(rows, old, source=None):
    if old["source_sha256"] != SOURCE_SHA or old["cases"] != len(IDS):
        raise ValueError("历史映射的来源不一致")
    for batch in (rows, old["entries"], *([source["cases"]] if source is not None else [])):
        if [r["id"] for r in batch] != IDS:
            raise ValueError("142 条编号须完整且唯一")
    for key in ("check", "method"):
        if len({r[key] for r in rows if len(r[key].strip()) >= 8}) != len(IDS):
            raise ValueError("保留方法或反例需逐项写明")
    for i, r in enumerate(rows):
        refs = r["bindings"]
        if (r["state"] not in STATES or r["surface"] not in PATHS or not refs or
                len(refs) != len(set(refs))):
            raise ValueError(f"{r['id']} 结论、归属或绑定异常")
        if "before" in r and (r["before"] not in STATES or r["before"] == r["state"] or not r.get("revision")):
            raise ValueError(f"{r['id']} 变更须说明审核依据")
        if source is not None:
            case, prior = source["cases"][i], old["entries"][i]
            if (digest(case) != prior["source_case_sha256"] or
                    any(case[k] != prior[k] for k in ("title", "date", "desired")) or
                    case["analysis"] != prior["previous_analysis"] or
                    [item["index"] for item in case["evidence"]] != prior["message_indices"]):
                raise ValueError(f"{r['id']} 原始内容与历史映射不一致")


@lru_cache(maxsize=None)
def mechanism(surface):
    label, function, test = PATHS[surface]
    module, name = function.split(".")
    path = f"beta/{module}.py"
    test_path = f"tests/test_{test}.py"
    source = (ROOT / path).read_text("utf-8").splitlines()
    matches = [i for i, line in enumerate(source, 1)
               if re.match(rf"^\s*(?:async )?(?:def|class) {name}\b", line)]
    if len(matches) != 1 or not (ROOT / test_path).is_file():
        raise ValueError(f"{surface} 需重新核对实现与测试位置")
    return label, function, f"{path}#L{matches[0]}", test_path


def binding(snap, ref):
    """Resolve exact current anchors without echoing product values, examples or customer text."""
    cfg, cat = snap["config"], snap["catalog"]
    kind, *keys = ref.split(".")
    key = keys[0] if keys else ""
    groups = {"s": "skills", "r": "scoped_methods", "m": "modes", "p": "policy"}
    if kind in groups:
        path = groups[kind]
        obj = cfg[path].get(key)
        if not obj and obj != 0:
            return None
        if isinstance(obj, dict) and obj.get("status") in {"retired", "disabled"}:
            return None
        return (path + "." + key + (" = " + str(obj) if kind == "p" else ""), digest(obj))
    if kind == "identity":
        return ("config.identity", digest(cfg["identity"])) if cfg.get("identity") else None
    if kind == "t":
        return ("tools." + key, digest(key)) if key in cfg["tools"] else None
    if kind == "w":
        obj = cfg["modes"]["sales"].get("markets", {}).get(key)
        return ("modes.sales.markets." + key, digest(obj)) if obj else None

    def public(row):
        return row["status"] == "approved" and row.get("audience", "customer") == "customer"

    entities = {e["id"]: e for e in cat["entities"] if public(e)}
    if kind == "x":
        records, label = [entities[key]] if key in entities else [], "entities"
    elif kind == "f":
        records = [f for f in entities.get(key, {}).get("facts", [])
                   if f["key"] == keys[1] and public(f)]
        label = "facts." + key + "." + keys[1]
    elif kind in ("q", "b", "i"):
        label = {"q": "prices", "b": "financial_terms", "i": "introductions"}[kind]
        records = [p for p in cat[label] if key in entities and p["product_id"] == key
                   and public(p) and (kind != "b" or p["kind"] == keys[1])]
        label += "." + ".".join(keys)
    elif kind == "u":
        label = "materials"
        records = [m for m in cat[label] if m["id"] == key and public(m)
                   and m["usage_permission"]["value"] is True
                   and m["usage_permission"]["state"] == "known"]
    elif kind in ("d", "j"):
        field = "destination_ids" if kind == "d" else "product_ids"
        label = "rules." + field + "." + key
        records = [r for r in snap["rules"] if public(r) and r["kind"] == "method"
                   and key in r["scope"][field] and r["value"]]
    elif kind == "a":
        label = "advisor_examples." + ".".join(keys)
        scope = keys[2] if len(keys) > 2 else ""
        def match(a):
            if not scope:
                return not a.get("product_ids") and not a.get("market")
            if scope == "tw":
                return a.get("market") == "tw" and not a.get("product_ids")
            return scope in a.get("product_ids", []) and not a.get("market") and scope in entities
        records = [a for a in cfg["advisor_examples"] if a["mode"] == key and
                   a["occasion"] == keys[1] and a["status"] in {"candidate", "approved"} and match(a)]
    else:
        raise ValueError("未知定位类型 " + ref)
    if not records:
        return None
    suffix = records[0]["id"] if len(records) == 1 and "id" in records[0] else f"{len(records)} 项"
    if kind == "a":
        controls = sorted({item for record in records for field in ("after_fields", "after_dimensions")
                           for item in record.get(field, [])})
        if controls:
            suffix += " · 自动示范须命中其一 " + " / ".join(controls)
    return (label + " · " + suffix, digest(records))


def audit(candidate):
    rows, old = read(SEED), read(INDEX)
    if hashlib.sha256(ORIGINAL.read_bytes()).hexdigest() != SOURCE_SHA:
        raise ValueError("原始记录已变化，请重做审核")
    source = read(ORIGINAL)
    validate(rows, old, source)
    if (candidate.get("trial_only") is not True or candidate["model_spec"]["model"] != "deepseek-flash" or
            candidate.get("digest") != digest({k: v for k, v in candidate.items() if k != "digest"})):
        raise ValueError("仅允许带有效指纹的 Flash 演练候选")
    resolved = {ref: binding(candidate, ref) for r in rows for ref in r["bindings"]}
    result = []
    for item, prior, review in zip(source["cases"], old["entries"], rows, strict=True):
        trace = {ref: resolved[ref] for ref in review["bindings"]}
        result.append(dict(review, title=item["title"], category=item["category"],
                           desired=item["desired"], date=item["date"],
                           source_indices=prior["message_indices"], old_layer=prior["layer"],
                           old_status=prior["status"], sha=prior["source_case_sha256"],
                           mechanism=mechanism(review["surface"]), trace=trace,
                           missing=[k for k, v in trace.items() if v is None]))
    return result


BASELINE = ROOT / "private/advisor-focus-20261216/flash/verified/candidate.json"
BASE_DIGEST = "ec5180e144d0395166f8f42e78946c3687e3d15deb856282b2a4f8543ef9bf39"


def compare(rows, baseline):
    """Differences in locators or content are not measurements of reply quality."""
    if (baseline.get("digest") != BASE_DIGEST or
            digest({k: v for k, v in baseline.items() if k != "digest"}) != BASE_DIGEST):
        raise ValueError("对照版已变化")
    old = {ref: binding(baseline, ref) for ref in {k for r in rows for k in r["bindings"]}}
    for r in rows:
        r["added"] = [ref for ref, now in r["trace"].items() if now and old[ref] is None]
        r["changed"] = [ref for ref, now in r["trace"].items() if now and old[ref] and now != old[ref]]


def without_evidence(value):
    """A new provenance hash is not itself a change to a method."""
    if isinstance(value, dict):
        return {k: without_evidence(v) for k, v in value.items() if k != "evidence"}
    if isinstance(value, list):
        return [without_evidence(v) for v in value]
    return value


def check_revision(rows, candidate, prior, second):
    """Check the two amendments against the exact version in which each was made."""
    for snapshot, expected in ((prior, PRIOR_SHA), (second, SECOND_SHA), (candidate, REVIEW_SHA)):
        if (snapshot.get("digest") != expected or
                digest({k: v for k, v in snapshot.items() if k != "digest"}) != expected):
            raise ValueError("版本变化，不得直接沿用本次业务审查结论")
    first, mid, last = (without_evidence(s) for s in (prior, second, candidate))
    for field, before, after in (("revision", first, mid), ("final_check", mid, last)):
        for r in rows:
            if r.get(field) and not any(binding(before, ref) != binding(after, ref) for ref in r["bindings"]):
                raise ValueError(f"{r['id']} 变更缺少对应配置")


def card(r):
    label, name, py, test = r["mechanism"]
    links = []
    for ref, value in r["trace"].items():
        if not value:
            links.append(f'<li class="warn">缺少定位 · {escape(ref)}</li>')
            continue
        action = "新定位" if ref in r["added"] else "记录有变" if ref in r["changed"] else "沿用"
        links.append(f'<li>{action} · <code>{escape(value[0])}</code> · {value[1][:10]}</li>')
    gap = '<strong class="warn">请复核定位</strong>' if r["missing"] else ""
    tags = " ".join(k for k in ("added", "changed", "missing") if r[k])
    note = ""
    if r.get("revision"):
        tags += " revision"
        prefix = "补充复核"
        if "before" in r:
            tags += " promoted"
            prefix = STATES[r["before"]] + " → " + STATES[r["state"]]
        note = f'<p class="delta"><strong>第二版 · {prefix}</strong>　{escape(r["revision"])}</p>'
    if r.get("final_check"):
        tags += " final"
        note += f'<p class="delta"><strong>末轮复核</strong>　{escape(r["final_check"])}</p>'
    state, category, ident = r["state"], escape(r["category"]), r["id"]
    indices = "、".join(map(str, r["source_indices"]))
    return f"""<article data-state="{state}" data-group="{category}" data-tags="{tags}" id="{ident}">
      <header><a href="#{ident}">{ident}</a> · {r["date"]} · {category} / {label}
        <b class="{state}">{STATES[state]}</b>{gap}</header>
      <h3>{escape(r["title"])}</h3>
      <p class="source">原诉求　{escape(r["desired"])}</p>
      <p>{escape(r["method"])}</p>{note}
      <p class="test"><strong>仍需验证</strong>　{escape(r["check"])}</p>
      <details><summary>查依据与适用范围</summary>
        <p>11 月 29 日登记 · 消息序号 {indices} · 原案指纹 <code>{r["sha"][:12]}</code></p>
        <p>12 月 5 日历史分类 · {escape(r["old_layer"])} · {escape(r["old_status"])}</p>
        <ul>{''.join(links)}</ul>
        <p><a href="../{py}">{name}</a>　<a href="../{test}">{test}</a></p>
      </details></article>"""


def render(rows, fingerprint):
    counts = Counter(row["state"] for row in rows)
    selection = "".join(f'<option value="{k}">{v}（{counts[k]}）</option>' for k, v in STATES.items())
    topics = "".join(f'<option>{escape(group)}</option>' for group in sorted({r["category"] for r in rows}))
    added = {k for r in rows for k in r["added"]}
    anchors = {k for r in rows for k in r["trace"]}
    absent = sum(len(r["missing"]) for r in rows)
    count = sum(len(r["trace"]) for r in rows)
    upgraded = sum("before" in r for r in rows)
    return """<!doctype html><html lang="zh-Hans"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>顾问接待经验 · 142 项逐条复核</title>
<style>
*{box-sizing:border-box}body{margin:0;background:#f3f6f7;color:#203847;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif}
main{max-width:1100px;margin:auto;padding:20px 20px 80px}h1{font-size:clamp(23px,4vw,34px);line-height:1.3;margin:8px 0}
p{margin:.55em 0}h3{margin:14px 0 2px;font-size:18px}
.hero{background:#0b3943;color:white;padding:24px 28px;border-radius:16px}
.hero p{color:#d5e6e6;max-width:850px}.hero small{letter-spacing:.06em;color:#9fdfd6}
.info{font-size:14px;padding:16px 4px;color:#496170}nav{position:sticky;top:0;background:#f3f6f7;
padding:10px 0;display:flex;align-items:center;flex-wrap:wrap;gap:8px;border-bottom:1px solid #d0dcdf}
input,select,button{font:inherit;font-size:14px;background:white;border:1px solid #b0c1c7;border-radius:7px;padding:9px;color:inherit;min-width:0}
input{flex:1 1 180px}button{cursor:pointer;background:#006a60;color:#fff}output{font-size:14px;font-weight:600;padding-left:4px}
section{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px;margin-top:12px;align-items:start}
article{background:#fff;padding:20px;border-radius:12px;border:1px solid #dde6e9;scroll-margin-top:136px}
header,.source{font-size:14px;color:#526977}header{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
a,summary{color:#00675c;text-decoration:none;cursor:pointer}a:hover{text-decoration:underline}
b{margin-left:auto;font-size:13px;border-radius:6px;padding:2px 7px;background:#f2f4f5}
.REVIEW,.warn{background:#ffede9;color:#a3351b}.DATA,.PART{background:#ffefcf;color:#764100}
.KEEP{color:#06695a;background:#e0f4ef}.ADAPT{color:#2e5693;background:#e5edff}
.delta{font-size:14px;color:#14665c}.test{font-size:14px;padding:10px;background:#f0f6f7;border-radius:6px}.test strong{color:#20556c}
details{font-size:14px;overflow-wrap:anywhere}ul{padding-left:18px}li{margin:6px 0}
@media(max-width:790px){section{grid-template-columns:1fr}main{padding:12px}.hero,article{padding:16px}
nav{position:static}input{flex-basis:100%}article{scroll-margin-top:12px}select{max-width:100%}}
</style><main>""" + f"""
<div class="hero"><small>CHINA2GO　/　接待 2.0　/　2026.12.16</small>
<h1>从业务反馈到接待方法</h1>
<p>142 条历史反馈逐项复核。先看顾问该怎么做、哪些情况例外，再看还缺什么。点击每项下方的依据可核对配置、来源序号和实现位置。</p>
<p>{'　·　'.join(f'{STATES[k]} {counts[k]}' for k in STATES)}</p></div>
<div class="info">
<p><strong>本页只检查业务经验写到了哪里。</strong> 顾问实际有没有用对，还需另看完整对话回放。以下数字均不表示模型答对的次数。</p>
<p><code>{PRIOR_SHA[:8]}</code> → <code>{SECOND_SHA[:8]}</code>　{upgraded} 项从部分支撑调整为有直接依据。选择「第二版补足」可逐项查看。超出拼团人数和临近出发的处理方法已更新，旧版强制交接条件仍待裁定。</p>
<p><code>{SECOND_SHA[:8]}</code> → <code>{fingerprint[:8]}</code>　铁路票增加方向与乘车日，顾问更注意区分同行人和讨论需求。江南慢游保留自由安排的条件。选择「末轮复核」可看相关条目。静态分类保持不变。</p>
<p>本地候选 <code>{fingerprint[:12]}</code> 与 <code>{BASE_DIGEST[:12]}</code> 对照。共核对 {count} 处引用，涉及 {len(anchors)} 个不同定位，其中新增 {len(added)} 个。缺少定位 {absent} 处。</p>
<p>有直接依据表示在配置或程序中找到对应做法。部分支撑表示仅覆盖部分情形，或原图不足以还原细节。缺现行资料及待裁定项只引用邻近资料来说明边界。调整项保留旧诉求并说明变化。</p>
<details><summary>证据和限制</summary>
<p>逐案比对 11 月 29 日原始登记与 12 月 5 日映射的编号、日期、诉求、分析、消息序号及内容散列。沿用历史摘要，未将缺失截图补写为原话。表中不展示个人信息或群聊原文。</p>
<p>每个定位都以当前对象为准。报价、费用和事实仅收录配置中已核可供客人查询的项目，仍需按团期、团型和条件核价。素材引用检查目录权限，未核实旧附件和真实投递。技能、方法和示范仅作演练。各产品、服务方式和市场的经验不得跨范围套用。</p>
<p>顾问示范按阶段、产品、市场和权限筛选。部分示范仅在当前回合更新相关需求或读取相应资料后才自动展示。主动请求技能时仍须遵守适用范围和邀联权限。<a href="../beta/advisor_dialogue.py">查看筛选实现</a></p>
<p>条目旁的散列是配置内容指纹。记录有变也可能只涉及来源。相关测试文件用于排查机制。此表未执行付费模型回放或逐项验收，不计算通过率，不写入运行配置。</p>
<p>原始登记 <code>{SOURCE_SHA}</code><br>候选指纹 <code>{fingerprint}</code></p></details></div>
<nav aria-label="筛选"><input id="q" type="search" placeholder="搜编号、业务问题或配置" aria-label="搜索">
<select id="state" aria-label="审核结论"><option value="">全部结论</option>{selection}</select>
<select id="group" aria-label="业务主题"><option value="">全部主题</option>{topics}</select>
<select id="tags" aria-label="定位变化"><option value="">全部定位</option><option value="final">末轮复核</option><option value="promoted">第二版补足</option><option value="revision">第二版复核</option><option value="added">含新增</option>
<option value="changed">含变化</option><option value="missing">缺少定位</option></select>
<button id="clear">重置</button><output aria-live="polite" id="total">142 项</output></nav>
<section>{''.join(map(card, rows))}</section>""" + """
<script>
const byId = id => document.getElementById(id);
const controls = ['state','group','tags'];
const entries = Array.from(document.querySelectorAll('article'), el => [el,el.textContent.toLowerCase()]);
function filter() {
 const q=byId('q').value.trim().toLowerCase();
 let n=0;
 for(const [el,text] of entries){
   el.hidden=!text.includes(q)||controls.some(k=>byId(k).value&&!el.dataset[k].split(' ').includes(byId(k).value));
   if(!el.hidden)n++;
 }
 byId('total').textContent=n ? n+' 项' : '没有匹配，试试重置';
}
for(const k of ['q',...controls])byId(k).addEventListener('input',filter);
byId('clear').onclick=()=>{for(const k of ['q',...controls])byId(k).value='';filter()};
</script></main></html>
"""


def check_published(path=OUTPUT):
    """A checkout without the private snapshots can still verify the redacted review."""
    rows, old = read(SEED), read(INDEX)
    validate(rows, old)
    page = path.read_text("utf-8")
    cards = re.findall(r'<article [^>]* id="(F\d{3})">(.*?)</article>', page, re.S)
    if [key for key, _ in cards] != IDS or not all(x in page for x in (REVIEW_SHA, SOURCE_SHA, PRIOR_SHA[:8], SECOND_SHA[:8])):
        raise ValueError("静态表缺项或版本不匹配")
    for (_, body), prior, r in zip(cards, old["entries"], rows, strict=True):
        label, function, _, test = mechanism(r["surface"])
        expected = [r["method"], r["check"], r.get("revision", ""), r.get("final_check", ""), STATES[r["state"]],
                    prior["title"], prior["desired"], prior["source_case_sha256"][:12],
                    "、".join(map(str, prior["message_indices"])), label, function, test]
        if (not all(escape(text) in body for text in expected)
                or body.count("<li>") != len(r["bindings"])):
            raise ValueError(f"{r['id']} 静态审查与配置或历史登记不一致")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--candidate", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--check", action="store_true", help="仅使用仓库文件核对静态表，不读取私有候选")
    args = parser.parse_args()
    if args.check:
        check_published(args.output)
        print("142 条静态审查与仓库记录一致，未读取原始群聊及候选")
        return
    if args.output.suffix.lower() != ".html":
        parser.error("请指定 HTML 报告路径")
    candidate = read(args.candidate)
    rows = audit(candidate)
    compare(rows, read(BASELINE))
    check_revision(rows, candidate, read(PRIOR), read(SECOND))
    args.output.write_text(render(rows, candidate["digest"]), encoding="utf-8", newline="\n")
    print(candidate["digest"], dict(Counter(r["state"] for r in rows)))
    missing = {r["id"]: r["missing"] for r in rows if r["missing"]}
    if missing:
        raise SystemExit(f"缺少定位，请逐项复核 {missing}")


if __name__ == "__main__":
    main()
