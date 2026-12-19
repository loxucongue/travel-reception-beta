import pytest

from beta.advisor_delivery import defer_early_replies, final_detail


@pytest.mark.parametrize("reverse",[True,False])
def test_one_terminal_reply_cannot_silence_the_other(reverse):
    reply={'kind':'consultation'}
    card={'kind':'recommendation','detail_key':'share_overview'}
    calls=[{'name':'present'},{'name':'read_catalog'},{'name':'present'}]
    args={0:reply if reverse else card,1:{'ids':['r']},2:card if reverse else reply}
    deferred={}
    assert final_detail(card)
    defer_early_replies(calls,args,deferred)
    assert args=={1:{'ids':['r']}}
    assert set(deferred)=={0,2}
    assert all(r['reason']=='reply_before_end_of_batch' for r in deferred.values())


def test_deliberately_nonfinal_detail_can_precede_the_direct_answer():
    card={'kind':'recommendation','detail_key':'share_overview','more_questions':True}
    answers={0:card,1:{'kind':'consultation'}}
    deferred={}
    assert not final_detail(card)
    defer_early_replies([{'name':'present'}]*2,answers,deferred)
    assert not deferred and len(answers)==2
