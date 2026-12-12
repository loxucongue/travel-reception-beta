"""Reproducible intake of the four supplied business pages; no network or legacy seed.

HTML is source evidence, never executable Agent instructions. All sections are
retained; only explicitly reviewed projections enter the rehearsal catalogue.
"""
import base64, hashlib, io, json, re, shutil, sys, warnings
from pathlib import Path
from urllib.parse import unquote
from bs4 import BeautifulSoup
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SOURCE = Path('C:/Users/24159/Desktop/柯总-旅游智能体/入境')
OUT = ROOT/'private/business-html-20261206'
NAMES = ['上蘇杭 _ CITS中國國旅環球-China2Go.html',
         'China北京更新增加２．０知識 _ CITS中國國旅環球-China2Go.html',
         '英文澳洲2.0.html', '中文 _ CITS中國國旅環球-China2Go.html']

def sha(raw): return hashlib.sha256(raw).hexdigest()
def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
def text(node): return node.get_text(' ', strip=True)

def extract():
    warnings.filterwarnings('ignore', category=UserWarning, module='bs4')
    OUT.mkdir(parents=True, exist_ok=True)
    sources=[]; blocks=[]; images=[]; blobs={}
    for n,name in enumerate(NAMES,1):
        original=SOURCE/name; raw=original.read_bytes()
        shutil.copy2(original,OUT/name)
        soup=BeautifulSoup(raw,'html.parser')
        body=soup.select_one('.elementor-widget-theme-post-content')
        if body is None or body.h1 is None: raise ValueError('Business content missing: '+name)
        for tag in body.select('script,style'):tag.decompose()
        record={'id':str(n),'name':name,'sha256':sha(raw),'bytes':len(raw),
                'title':text(body.h1),'text_chars':len(text(body)),'sections':[]}
        for i,section in enumerate(x for x in body.select('.sec') if x.h2):
            sid=f'{n}-s{i+1}'
            b={'id':sid,'source_id':str(n),'title':text(section.h2),'text':text(section),
               'tables':[[[text(c) for c in row.find_all(['th','td'],recursive=False)] for row in t.select('tr')] for t in section.select('table')],
               'groups':[]}
            # Document-authored paragraph boundaries, not keyword classification.
            for qi,q in enumerate(section.select('.q')):
                siblings=[]
                for el in q.next_siblings:
                    if getattr(el,'name',None) and 'q' in el.get('class',[]):break
                    if getattr(el,'name',None):siblings.append(el)
                b['groups'].append({'id':f'{sid}-q{qi+1}','title':text(q),
                    'text':'\n'.join(text(e) for e in siblings),
                    'answers':[text(e) for e in siblings if 'say' in e.get('class',[])],
                    'tables':[[[text(c) for c in row.find_all(['th','td'],recursive=False)] for row in t.select('tr')] for e in siblings for t in ([e] if e.name=='table' else e.select('table'))]})
            blocks.append(b);record['sections'].append(sid)
        for i,img in enumerate(body.select('img')):
            src=img.get('src','');item={'source_id':str(n),'index':i,'alt':img.get('alt',''),
                'parent_text':text(img.parent)[:700],'status':'unresolved'}
            row=img.find_parent('tr')
            cells=row.find_all(['th','td'],recursive=False) if row else []
            nearby=[text(a) for a in list(img.parents)[:3] if len(text(a))<250]
            label=' '.join(nearby)
            if item['alt'].startswith('圖'):
                item['asset_code']=item['alt'].split('・')[0].strip()
            if cells and re.fullmatch(r'[A-Z]{1,2}\d+',text(cells[0])):
                item['asset_code']=text(cells[0])
                item['parent_text']=text(cells[3]) if len(cells)>3 else label
            else:
                codes=re.findall(r'(?<![A-Z0-9])(?:Z[A-Z]|[A-HMSTX])\d+(?![A-Z0-9])',label)
                if len(set(codes))==1:item['asset_code']=codes[0]
            try:
                if src.startswith('data:image/'):
                    raw_image=base64.b64decode(src.split(',',1)[1],validate=True)
                    item['source_type']='embedded'
                elif not src.startswith(('http:','https:')):
                    path=(SOURCE/unquote(src)).resolve()
                    if not path.is_relative_to(SOURCE.resolve()):raise ValueError('Image escapes source directory')
                    raw_image=path.read_bytes();item['source_type']='local';item['relative_path']=unquote(src)
                else:
                    item.update(source_type='remote',url=src);images.append(item);continue
                with Image.open(io.BytesIO(raw_image)) as im:
                    im.verify()
                with Image.open(io.BytesIO(raw_image)) as im:
                    width,height=im.size;fmt=im.format
                digest=sha(raw_image);ext={'JPEG':'.jpg','PNG':'.png','WEBP':'.webp','GIF':'.gif'}.get(fmt,'.img')
                target=ROOT/'data/blobs'/digest;target.parent.mkdir(parents=True,exist_ok=True)
                if not target.exists():target.write_bytes(raw_image)
                item.update(status='extracted',sha256=digest,blob_path=target.relative_to(ROOT).as_posix(),
                    width=width,height=height,mime_type=Image.MIME.get(fmt,'application/octet-stream'))
                blobs[digest]=item
            except (OSError,ValueError) as exc:item['error']=str(exc)[:200]
            images.append(item)
        sources.append(record)
    archives=json.loads((ROOT/'private/business-intake-20261206/manifest.json').read_text(encoding='utf8'))['archives']
    for archive in archives:
        for entry in archive['entries']:
            if Path(entry['name']).suffix.lower() not in ('.jpg','.jpeg','.png','.webp'):continue
            original=ROOT/entry['path'];raw=original.read_bytes()
            if sha(raw)!=entry['sha256']:raise ValueError('ZIP asset hash changed')
            with Image.open(io.BytesIO(raw)) as im:
                mime=Image.MIME.get(im.format,'application/octet-stream')
                im.verify()
            target=ROOT/'data/blobs'/entry['sha256']
            if not target.exists():target.write_bytes(raw)
            item={'source_id':'zip-'+archive['key'],'source_type':'archive','name':entry['name'],
                'sha256':entry['sha256'],'blob_path':target.relative_to(ROOT).as_posix(),
                'mime_type':mime,'status':'extracted'}
            code=re.match(r'^((?:Z[A-Z]|[A-HMSTX])\d+)_',Path(entry['name']).name)
            if code:item['asset_code']=code[1]
            elif Path(entry['name']).stem.startswith('圖'):
                item['asset_code']=Path(entry['name']).stem.split('_')[0]
            with Image.open(io.BytesIO(raw)) as im:item['width'],item['height']=im.size
            images.append(item);blobs.setdefault(item['sha256'],item)
    result={'sources':sources,'sections':blocks,'images':images,'unique_blobs':list(blobs.values())}
    save(OUT/'extracted.json',result)
    return result

if __name__=='__main__':
    result=extract()
    print(json.dumps({'sources':len(result['sources']),'sections':len(result['sections']),
        'image_occurrences':len(result['images']),'unique_blobs':len(result['unique_blobs']),
        'unresolved_images':sum(i['status']!='extracted' for i in result['images'])}))
