"""Exercise real execution and historical comparison with no provider network."""

import asyncio
import json

import pytest
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import reception
from beta.db import Job, Record
from test_advisor_delivery import setup, agent, messages, snapshot
import test_advisor_execution_receipts as fixtures

env = fixtures.env


def combined():
    cfg, graph = setup()
    cfg["delivery_choices"]["combined_answers"] = True
    return compile_catalog_release(cfg, graph, trial=True)


def test_multiple_tasks_are_completed_before_one_answer(env):
    sessions, _ = env
    with sessions() as db:
        db.get(Record, "r").payload = combined()
        db.commit()

    class Guest:
        rounds = 0

        def __init__(self, *a):
            pass

        async def stream(self, system, history, tools, *a):
            Guest.rounds += 1
            assert "turn_task" in system
            wire = {s["function"]["name"]: s["function"] for s in tools}
            assert "related_advice" in wire["consult_guest"]["description"]
            assert (
                "related_advice"
                not in wire["consult_guest"]["parameters"]["properties"]
            )
            assert "related_advice" in wire["present"]["parameters"]["properties"]
            args = dict(
                kind="reply",
                ids=["r"],
                reply_fields=["answer.offer"],
                display_language="en",
            )
            if Guest.rounds == 1:
                yield dict(
                    type="tool", name="present", id="early", arguments=json.dumps(args)
                )
                yield dict(
                    type="tool",
                    name="read_catalog",
                    id="read",
                    arguments=json.dumps({"ids": ["r"]}),
                )
            else:
                assert Guest.rounds == 2
                assert (
                    json.loads(history[-2]["content"])["reason"]
                    == "reply_before_end_of_batch"
                )
                assert json.loads(history[-1]["content"])["status"] == "success"
                yield dict(
                    type="tool",
                    name="present",
                    id="together",
                    arguments=json.dumps(dict(args, related_advice="My suggestion.")),
                )

    asyncio.run(reception(sessions, "j", Guest))
    with sessions() as db:
        assert db.get(Job, "j").status == "completed"
        (only,) = messages(db)
        assert only.payload["content"] == "My suggestion.\n\nEnglish Qualified service"
        receipt = only.payload["source_receipt"]
        assert receipt["has_advisor_preface"] and "My suggestion." not in str(receipt)


def test_no_partial_output_when_source_invalid_and_no_permission_expansion(env):
    sessions, _ = env
    args = dict(
        kind="reply",
        ids=["r"],
        reply_fields=["answer.missing"],
        related_advice="A thought",
    )
    with sessions() as db:
        with pytest.raises(ValueError, match="not enabled"):
            agent(db, snapshot()).execute("present", args, "old")
        e = agent(db, combined())
        assert e.execute("present", args, "unknown")["status"] != "success"
        assert not messages(db)
        args["reply_fields"] = ["answer.offer"]
        first = e.execute("present", args, "repeat")
        assert first["status"] == "success" and first == e.execute(
            "present", args, "repeat"
        )
        assert len(messages(db)) == 1
