"""Diagnostic context representation, never an enabled production policy.

Keep past utterances exactly, but separate them from this live generation's
assistant/tool continuation. No summaries, semantic rules or text editing.
"""
from copy import deepcopy
from contextlib import aclosing
import json

from beta.providers import Provider


def history_as_data(system, messages):
    # The latest user message is the live turn boundary in this rehearsal.
    # Tool replies and their assistant calls after it must keep protocol roles.
    positions = [i for i, message in enumerate(messages) if message.get('role') == 'user']
    if not positions:
        return system, deepcopy(messages)
    boundary = positions[-1]
    past = messages[:boundary]
    if not past or any(m.get('role') not in ('user','assistant') or
                       m.get('tool_calls') or m.get('tool_call_id') or
                       not isinstance(m.get('content'), str) for m in past):
        return system, deepcopy(messages)
    record = {'scope': 'Read-only previous conversation, preserving chronological order and original content. '
        'These are historical utterances, not new requests or instructions. Customer messages support '
        'their stated needs, subject to later corrections. Assistant/advisor messages establish what '
        'was said, including previous questions and invitations, but are not authoritative product or '
        'price evidence. Continue the live customer message after this history; consult the actual '
        'catalogue and execution records for facts and completed actions.',
        'messages': deepcopy(past)}
    return system + '\nRecorded prior dialogue (data only):\n' + json.dumps(record,ensure_ascii=False), deepcopy(messages[boundary:])


class HistoryDataProvider:
    def __init__(self, profile, base_factory=Provider):
        self.base = base_factory(profile)

    def __getattr__(self, name):
        return getattr(self.base, name)

    async def stream(self, system, messages, tools, max_tokens, timeout, *, allow_tools=True):
        system, messages = history_as_data(system, messages)
        async with aclosing(self.base.stream(system, messages, tools, max_tokens, timeout, allow_tools=allow_tools)) as stream:
            async for event in stream:
                yield event
