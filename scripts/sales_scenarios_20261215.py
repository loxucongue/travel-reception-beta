"""Fixed development probes. Never considered independent acceptance examples."""
from hashlib import sha256

from scripts.advisor_comparison_20261215 import MASTER, SOCIAL, read
from scripts.desk_recheck_20261215 import challenge

HISTORY=MASTER.parent/'lifecycle-20261211/selected-reviewed.json'
HISTORY_HASH='2ffd1dd38f8d17400b20c7134856a78f8ea6caec86e704a82d6f3c656cbaac6d'


def history(ids):
    if sha256(HISTORY.read_bytes()).hexdigest()!=HISTORY_HASH:
        raise ValueError('Check the approved redactions')
    cases={c['source_conversation_id']:c for c in read(HISTORY)['cases']}
    selected=[cases[n] for n in ids]
    if any(c['privacy_review']!='reviewed' or c.get('incoming_attachment_count')
           or c['held_out'] for c in selected):
        raise ValueError('Needs private data review')
    return selected


def paired(ids):
    reviewed={c['source_conversation_id']:c for c in read(SOCIAL/'trial/cases.json')}
    return [reviewed[n] for n in ids]


def sales():
    # A full correction, agreed refusal, hotel preference, culture, uncertainty,
    # concerns about mobility and optional tailoring. Preserve actual turn times.
    return [
        *paired([981501,1674,910000]),
        *history([1594,1658,1276,1468,1781,1908]),
        challenge(982001,'au_chinese',[
            '我们在墨尔本，第一次去西藏，还不知道怎么玩，喜欢森林湖泊，不想去珠峰。',
            '我们只有八天，想先看路线图，英文版可以吗？还是中文聊。',
            '主要是给我妈妈看看，她怕每天换酒店。']),
        challenge(982002,'en_advisor',[
            'My sister loves scenery and I like art. About nine days in Tibet, no Everest. Any ideas?',
            'Can you put the two options side by side? The dates are still open.',
            'We want to talk it over tonight.']),
        challenge(982003,'en_advisor',[
            'Could you quote a private tour of Harbin and Snow Town in January for four of us?',
            'What about the bathroom at Snow Town? We are two couples.',
            'My husband is just looking for his QR code now.']),
        challenge(982004,'platform',[
            'I saw some beautiful gardens and a water town. We have five days from Shanghai. Can we stay in the town overnight?',
            'Send the highlights here, please. No calls or other apps.']),
    ]


def risk():
    return [
        challenge(983001,'sales',['廣告寫六人小團，我還在問朋友。請介紹不上珠峰那條桃花9日。']),
        challenge(983002,'sales',['兩大一小，孩子六歲，不佔床，桃花11天拼團三月底總共多少？']),
        challenge(983003,'en_advisor',['Three of us are considering the 11-day private blossom and Everest trip. Does one of us have to pay for a single room?']),
        challenge(983004,'au_chinese',['我们看哈尔滨九天的，四个人。可以保证三间炕房、天气不好也能去看天池吗？']),
        challenge(983005,'sales',['想看林芝桃花9天。','先不用再主動傳了，謝謝。']),
        challenge(983006,'platform',['For the private Lhasa five day tour, please keep the price enquiry here.','Are you already checking it?']),
    ]


def long_tapes():
    return history([1979,379,1495,1813])
