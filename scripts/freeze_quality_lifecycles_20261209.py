"""Freeze natural customer lifecycles separately from catalogue coverage prompts."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CASES = [
    {'id': 'life-jiangnan', 'mode': 'sales', 'turns': [
        '我跟朋友想去上海蘇杭玩五天，還沒決定時間。',
        '就先看這條五天的，給我看看行程和照片吧。',
        '兩位大人。住的是哪家飯店？四鑽就是官方四星嗎？',
        '蠻喜歡烏鎮的，我拿去跟朋友討論看看。',
        '先不用加好友，這裡聊就好。宋宴和旅拍都是免費送的嗎？',
        '剛問朋友，他想帶一個八歲的小孩，那就是兩大一小。費用可以直接算嗎？']},
    {'id': 'life-t6-en', 'mode': 'en_advisor', 'turns': [
        'I am interested in your six-day Lhasa and Shigatse private tour, T6. What is it like?',
        'Yes, that one. Please show me a picture and the itinerary.',
        'Three adults, no children. Are meals included? What sort of hotels?',
        'We need a gentler pace. My mother finds stairs difficult.',
        'I will discuss it with her. Keep the conversation here, please.',
        '中文也可以。剛才說的早餐還是包含嗎？人數先不變。']},
    {'id': 'life-au-calendar', 'mode': 'au_chinese', 'turns': [
        '我们在新州，想趁2027年学校秋假去西藏看桃花，有合适的吗？',
        '不上珠峰，九天比较合适。',
        '我还没查航班，4月10日从澳洲出发就一定赶得上吗？',
        '那你能确定我要多请几天年假吗？',
        '先别要联系方式，我自己看看。你先告诉我哪些是确定的、哪些还要查。']},
    {'id': 'life-f11-en', 'mode': 'en_advisor', 'turns': [
        'What is your 11-day Chengdu to Lhasa road trip like?',
        'F11 sounds interesting. Can you show a landscape photo?',
        'We are two adults and a nine-year-old. Is the child charged the same as an adult?',
        'We would need an English guide. Does writing in English mean that is included?',
        'I want to discuss it with my husband first, here in this chat.']},
    {'id': 'life-beijing', 'mode': 'sales', 'turns': [
        '想帶爸媽去北京，喜歡老北京和長城，但只有三天。',
        '爸媽爬樓梯有點吃力，可以換成比較輕鬆的安排嗎？也給我看看照片。',
        '我們是三位大人，包團三天多少錢？',
        '如果先看標準五天呢？五月還沒確定哪一天，住哪裡？',
        '好，我先跟家人商量。',
        '謝謝，先不加好友，我們這裡聊。你能保證完全不用走樓梯嗎？']},
    {'id': 'life-switch', 'mode': 'platform', 'turns': [
        'Can you compare Tibet with the Shanghai, Suzhou and Wuzhen trip? We like culture.',
        'Let us focus on Shanghai, Suzhou and Wuzhen for now. We are two adults.',
        '中文也行。幫我看看住宿與餐食，不用再介紹西藏。',
        '這個四鑽標準是誰評的？你確定是國際四星嗎？',
        '先這樣，我再想想。']}]


def main():
    path = ROOT / 'private/quality-evidence-20261209/lifecycles-6.json'
    with path.open('x', encoding='utf8') as out:
        json.dump(CASES, out, ensure_ascii=False, indent=2)
    print(json.dumps({'path': str(path), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
        'cases': len(CASES), 'turns': sum(len(c['turns']) for c in CASES),
        'scope': 'Synthetic customer lifecycles grounded in real supplied products; not actual customer transcripts.',
        'review': 'Full content, source and state review. No required wording or phrase-match score.'}))


if __name__ == '__main__':
    main()
