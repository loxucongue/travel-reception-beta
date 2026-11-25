"""Fetch each real entrance and its first-party JS/CSS; reject SPA HTML-as-JS."""
import hashlib
from html.parser import HTMLParser
import json
import sys
from urllib.parse import urljoin, urlparse
import urllib.request


class Assets(HTMLParser):
    def __init__(self):
        super().__init__(); self.paths=[]
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=='script' and a.get('src'):self.paths.append(a['src'])
        if tag=='link' and a.get('rel')=='stylesheet' and a.get('href'):self.paths.append(a['href'])


def fetch(url):
    req=urllib.request.Request(url,headers={'User-Agent':'reception-beta-deployment-check'})
    with urllib.request.urlopen(req,timeout=20) as r:
        content=r.read()
        return {'url':url,'final_url':r.url,'status':r.status,'content_type':r.headers.get('Content-Type',''),'sha256':hashlib.sha256(content).hexdigest()},content


roots=['http://47.82.3.154/','https://www.travlegu.com/','https://preview.travlegu.com/','https://desk-preview.travlegu.com/']
if '--beta' in sys.argv:roots.append('https://www.travlegu.com/__reception_beta/')
results=[]
for url in roots:
    meta,body=fetch(url)
    assert meta['status']==200 and 'html' in meta['content_type'],meta
    parser=Assets();parser.feed(body.decode('utf8'))
    assets=[]
    for path in parser.paths:
        full=urljoin(url,path)
        if urlparse(full).netloc!=urlparse(url).netloc:continue
        m,data=fetch(full)
        assert m['status']==200 and 'html' not in m['content_type'] and not data.lstrip().startswith(b'<!doctype'),m
        assets.append(m)
    assert assets, 'No first-party assets detected: '+url
    results.append({'entry':meta,'assets':assets})
print(json.dumps(results))
