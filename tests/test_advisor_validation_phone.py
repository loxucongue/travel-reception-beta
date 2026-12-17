"""Untrusted customer content, version boundaries and clinical separation of attempts."""
import json
import pytest

from scripts.advisor_validation_phone import public_text, render
from scripts.advisor_validation_review import stage_gate


def test_phone_untrusted_customer_text_cannot_execute_and_contact_masked():
    original='可否</script><b>测</b>，TESTguest234？'
    guest=public_text({'text':original})
    assert '<b>' in guest['text'] and 'TESTguest234' not in guest['text']
    data={'chats':[guest],'photos':{},'newest':'Q'}
    printout=render(data)
    script=printout.split('id="dataset">')[1].split('</script>')[0]
    assert not '<' in script and json.loads(script)==data
    assert 'innerHTML' not in printout and "default-src 'none'" in printout


def test_price_labels_only_change_derived_card():
    label='CNY 8670 / 人 · 3–3 人 · 2027-07-01 至 2027-09-24'
    assert public_text({'text':label})['text']==label
    assert public_text({'card':label})['card']=='CNY 8670 / 人 · 3 人\n2027-07-01 至 2027-09-24'
    assert '2–3 人' in public_text({'card':'2–3 人'})['card']


def attempt(cid,version='v',runtime='a',grade='可用',critical=False,observed=True):
    return dict(cid=cid,version=version,runtime=runtime,grade=grade,critical=critical,observed=observed)


def test_runner_cannot_combine_output_from_different_configurations_or_executables():
    for prior in (attempt(1,version='f'),attempt(1,runtime='b'),attempt(1,observed=False,grade='中断')):
        with pytest.raises(ValueError,match='lacks complete'):
            stage_gate('facts',[prior,attempt(2)],(1,2))


def test_unacceptable_or_unfavorable_answer_cannot_be_sampled_away():
    for failure in (attempt(1,grade='不可接受',critical=True),attempt(1,grade='影响接待')):
        with pytest.raises(ValueError):
            stage_gate('facts',[failure,attempt(1),attempt(2)],(1,2))
    first=stage_gate('facts',[attempt(1,grade='中断',observed=False),attempt(1,grade='可润色'),
                              attempt(2)],(1,2))
    assert first[1]['grade']=='可润色'
