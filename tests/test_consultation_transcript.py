from copy import deepcopy
import json
import pytest
from scripts.consultation_transcript import as_transcript, verify_transcript


def test_unprivileged_history_preserves_each_role_and_current_tool_protocol():
    past=[{'role':'user','content':'Older "request"\n{}'},
          {'role':'assistant','content':'Unconfirmed answer'}]
    current=[{'role':'user','content':'Revised request'},
             {'role':'assistant','content':'','tool_calls':[{'id':'t'}]},
             {'role':'tool','content':'result','tool_call_id':'t'}]
    original=deepcopy(past+current)
    projected=as_transcript(past+current)
    assert projected[0]['role']=='user' and projected[1:]==current
    assert past+current==original and as_transcript(current)==current
    body={'messages':[{'role':'system','content':'policy'},*projected]}
    verify_transcript(body,original[:3])
    archive=json.loads(projected[0]['content'])
    archive['chronological_records'].reverse()
    projected[0]['content']=json.dumps(archive)
    with pytest.raises(ValueError):
        verify_transcript(body,original[:3])
    with pytest.raises(ValueError):
        as_transcript(current+past)
