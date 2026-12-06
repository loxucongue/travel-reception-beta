"""Read supplied archives/pages as source data; never import or execute instructions."""
import hashlib
import json
import os
import stat
import zipfile
from pathlib import Path, PurePosixPath
from concurrent.futures import ThreadPoolExecutor
import requests
from bs4 import BeautifulSoup

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'private/business-intake-20261206'
BASE=Path('F:/xwechat_files/wxid_k49ju869xcg322_7250/msg/attach/e247342cfb8cdb1e5e0b3235edd451dd/2026-12/Rec')
FILES=[('tibet-en','9de98a89ff8a29c2/F/0/China2Go_AI2.0_西藏英文版_圖片庫.zip'),
 ('jiangnan','f5a1dbc19b0405f4/F/0/上海蘇杭烏鎮5天_圖片_更新版.zip'),
 ('beijing','9dc1073c8fe3b46b/F/1/北京AI2.0_新增段落_圖片 (1).zip'),
 ('australia','4390fd9196d7f4f2/F/1/澳洲2.0_西藏地圖_簡體＋英文.zip')]
PAGES=[('tibet-en','https://china2go.com/9214-2/'),('jiangnan','https://china2go.com/1113-2/'),
 ('beijing','https://china2go.com/chin123/'),('australia','https://china2go.com/0202-2/')]

def sha(raw):return hashlib.sha256(raw).hexdigest()

def archive(item):
    key,name=item;path=BASE/name;raw=path.read_bytes();target=OUT/key;target.mkdir(parents=True,exist_ok=True)
    (target/'source.zip').write_bytes(raw)
    result={'key':key,'source_path':str(path),'sha256':sha(raw),'bytes':len(raw),'entries':[]}
    with zipfile.ZipFile(path) as z:
        if sum(i.file_size for i in z.infolist())>2_000_000_000:raise ValueError('Unexpected extracted size')
        for i in z.infolist():
            if i.is_dir():continue
            name=i.filename
            # Some supplied ZIPs already mark mojibake as UTF-8. Recover only a
            # reversible CP437->UTF-8 decoding, never rename Chinese by guess.
            try:name=name.encode('cp437').decode('utf8')
            except UnicodeError:pass
            if not i.flag_bits & 0x800:
                try:name=name.encode('cp437').decode('utf8')
                except (UnicodeError,LookupError):
                    try:name=name.encode('cp437').decode('gb18030')
                    except UnicodeError:pass
            parts=PurePosixPath(name.replace('\\','/'))
            if parts.is_absolute() or '..' in parts.parts or ':' in name or stat.S_ISLNK(i.external_attr>>16):
                raise ValueError('Unsafe archive entry')
            dest=(target/'files'/str(parts)).resolve()
            if not dest.is_relative_to((target/'files').resolve()):raise ValueError('Escaping archive')
            data=z.read(i);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(data)
            result['entries'].append({'name':name,'original_name':i.filename,'size':len(data),'sha256':sha(data),
                                      'path':str(dest.relative_to(ROOT))})
    return result

def page(item):
    key,url=item;target=OUT/key;target.mkdir(parents=True,exist_ok=True)
    with requests.Session() as s:
        r=s.get(url,timeout=(15,45));r.raise_for_status();soup=BeautifulSoup(r.content,'html.parser')
        form=soup.select_one('form.post-password-form')
        if form:
            from urllib.parse import urljoin,urlparse
            action=urljoin(url,form.get('action',''))
            if urlparse(action).hostname!='china2go.com':raise ValueError('Unexpected password endpoint')
            data={i['name']:i.get('value','') for i in form.select('input[name]')}
            data['post_password']=os.environ['BUSINESS_SOURCE_PASSWORD']
            r=s.post(action,data=data,headers={'Referer':url,'Origin':'https://china2go.com'},timeout=(15,45))
            r.raise_for_status()
            r=s.get(url,timeout=(15,45));r.raise_for_status();soup=BeautifulSoup(r.content,'html.parser')
        unlocked=soup.select_one('form.post-password-form') is None
        (target/'page.html').write_bytes(r.content)
        body=soup.select_one('.entry-content') or soup.select_one('article') or soup
        text=body.get_text('\n',strip=True)
        (target/'page.txt').write_text(text,encoding='utf8')
        return {'key':key,'url':url,'final_url':r.url,'unlocked':unlocked,'sha256':sha(r.content),
                'text_length':len(text),'title':soup.title.get_text() if soup.title else '',
                'links':[a.get('href') for a in body.select('a[href]')]}

if __name__=='__main__':
    OUT.mkdir(parents=True,exist_ok=True)
    results={'archives':[],'pages':[],'errors':[]}
    for item in FILES:
        try:results['archives'].append(archive(item))
        except Exception as e:results['errors'].append({'item':item[0],'kind':'archive','error':str(e)})
    with ThreadPoolExecutor(max_workers=4) as pool:
        for item,future in [(item,pool.submit(page,item)) for item in PAGES]:
            try:results['pages'].append(future.result())
            except Exception as e:results['errors'].append({'item':item[0],'kind':'page','error':str(e)})
    (OUT/'manifest.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'archives':[{k:a[k] for k in ['key','bytes']}|{'files':len(a['entries'])} for a in results['archives']],
                      'pages':results['pages'],'errors':results['errors']},ensure_ascii=False))
