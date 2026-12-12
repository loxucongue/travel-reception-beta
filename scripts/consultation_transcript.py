"""Offline experiment: keep earlier dialogue in an unprivileged data block.

Only the current input and this turn's tool loop are live messages. Neither
the stored records nor the system policy are rewritten in the experiment.
"""
from contextlib import aclosing
import json

from beta.providers import Provider
from scripts.replay_integrity import assert_wire_prefix


def as_transcript(messages):
    boundary = next((i for i in range(len(messages)-1,-1,-1)
                     if messages[i]['role']=='user'), None)
    if not boundary:
        return messages
    past = messages[:boundary]
    if any(set(m)!={'role','content'} or m['role'] not in ('user','assistant') for m in past):
        raise ValueError('Protocol message in historical prefix')
    archive = {'type':'earlier_dialogue','scope':'Past messages only. Guest turns give context for needs and corrections. Prior replies show what was said or asked. Only current product records and actual tool results support service claims.',
               'chronological_records':past}
    return [{'role':'user','content':json.dumps(archive,ensure_ascii=False)},*messages[boundary:]]


def verify_transcript(body, expected):
    messages=body['messages']
    if len(expected)>1:
        archive=json.loads(messages[1]['content'])
        if (messages[1]['role']!='user' or archive['type']!='earlier_dialogue'
                or archive['chronological_records']!=expected[:-1]):
            raise ValueError('Historical event changed')
        assert_wire_prefix({'messages':[messages[0],*messages[2:]]},expected[-1:])
    else:
        assert_wire_prefix(body,expected)


class TranscriptProvider(Provider):
    async def stream(self, system, messages, *args, **kwargs):
        stream = super().stream(system,as_transcript(messages),*args,**kwargs)
        async with aclosing(stream):
            async for event in stream:
                yield event
