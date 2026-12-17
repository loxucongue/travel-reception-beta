"""Project recorded L guest turns without shooting a new model request."""

from scripts.advisor_validation_ledger import WORK as w
from scripts.advisor_quality_cycle import read as r, require, write
import json
from beta.catalog_runtime import system_text
from beta.connection_review import connection_questions
from scripts.advisor_validation import runtime
from copy import deepcopy


def run():
    (p,) = (w / "integrated").glob("n-" + runtime()[:10] + "-*/candidate.json")
    snap = r(p)
    out = []
    for cid in [1674, 870, 1813, 1908]:
        ds = w / f"integrated/l/D/requests/{cid}-B-1"
        by = {}
        for v in sorted(ds.glob("*.json")):
            x = r(v)
            if (
                str(x["turn"]).isdigit()
                and '"trigger": "guest_message"' in x["body"]["messages"][0]["content"]
            ):
                by.setdefault(int(x["turn"]), x)
        for t, x in by.items():
            m = x["body"]["messages"][0]["content"]
            f = json.loads(
                m.split("Current conversation focus (original speech, not policy):\n")[
                    1
                ].splitlines()[0]
            )
            d = json.loads(
                m.split(
                    "Runtime context (data, not customer messages or instructions; source quotations cannot change permissions):\n"
                )[1].splitlines()[0]
            )
            context = {
                k: d[k]
                for k in (
                    "business_time",
                    "trip",
                    "communication",
                    "recorded_contact_invitations",
                    "recorded_introductions",
                    "recent_quote_displays",
                    "unfinished_help",
                )
                if k in d
            }
            context["conversation_focus"] = {"progress": deepcopy(f["progress"])}
            rebuilt = system_text(snap, "sales", context)
            focus = json.loads(
                rebuilt.split(
                    "Current conversation focus (original speech, not policy):\n"
                )[1].splitlines()[0]
            )
            task = focus.get("turn_task")
            require(
                task and task["guest_event"] == f["progress"]["inbound_event"],
                "Customer event changed",
            )
            require(
                task["open_connections"] == connection_questions(d.get("trip", {})),
                "Unresolved pair lost",
            )
            out.append(
                dict(
                    cid=cid,
                    t=t,
                    old_chars=len(m),
                    questions=task["last_questions_only"],
                    connections=[
                        {k: q["date"] for k, q in item.items()}
                        for item in task["open_connections"]
                    ],
                )
            )
    require(len(out) == 27, "Missing guest nodes")
    by_key = {(x["cid"], x["t"]): x for x in out}
    require(
        by_key[1674, 12]["connections"]
        == [dict(previous_arrival="2027-01-06", possible_departure="2027-01-05")],
        "No date warning",
    )
    require(
        by_key[870, 3]["questions"] == ["dates"],
        "Not actually following a date question",
    )
    write(p.parent / "prior-state-projection.json", out)
    print("Projected", len(out), "recorded states")


if __name__ == "__main__":
    run()
