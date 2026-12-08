"""Read-only evidence pack for delegated source review; never approves content."""
import hashlib
import json
from pathlib import Path
from PIL import Image, ImageOps, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'private/business-html-20261206'
OUT = ROOT / 'private/quality-review-20261208'


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    graph = json.loads((SOURCE / 'catalog.json').read_text('utf8'))
    intake = json.loads((SOURCE / 'extracted.json').read_text('utf8'))
    metadata = {}
    for item in intake['images']:
        metadata.setdefault(item.get('sha256'), []).append(item)
    rows = []
    for index, material in enumerate(graph['materials']):
        path = ROOT / material['blob_path']
        with Image.open(path) as img:
            dimensions = list(img.size)
        assert hashlib.sha256(path.read_bytes()).hexdigest() == material['sha256']
        rows.append({'index': index, **material, 'dimensions': dimensions,
                     'sources': metadata.get(material['sha256'], [])})
    (OUT / 'material-evidence.json').write_text(json.dumps(rows, ensure_ascii=False, indent=2), 'utf8')
    font = ImageFont.truetype('C:/Windows/Fonts/msyh.ttc', 14)
    for start in range(0, len(rows), 24):
        sheet = Image.new('RGB', (1200, 1536), 'white')
        draw = ImageDraw.Draw(sheet)
        for slot, row in enumerate(rows[start:start + 24]):
            x, y = (slot % 4) * 300, (slot // 4) * 256
            with Image.open(ROOT / row['blob_path']) as img:
                thumb = ImageOps.contain(img.convert('RGB'), (292, 203))
                sheet.paste(thumb, (x + (300 - thumb.width)//2, y))
            sources = row['sources']
            label = f"#{row['index']} {row['status']} {row['dimensions']}"
            code = ','.join(dict.fromkeys(s.get('asset_code') or s.get('alt', '') for s in sources))
            draw.text((x+4, y+204), label, font=font, fill='black')
            draw.text((x+4, y+225), code[:32], font=font, fill='black')
        sheet.save(OUT / f'sheet-{start//24:02d}.jpg', quality=90)
    pending = []
    for e in graph['entities']:
        if e['status'] in ('imported', 'conflict'):
            pending.append(e)
    (OUT / 'pending-knowledge.json').write_text(json.dumps(pending, ensure_ascii=False, indent=2), 'utf8')
    (OUT / 'pending-knowledge.txt').write_text('\n\n'.join(e['id']+' '+str(e['names'])+'\n'+
        '\n'.join(str(f['value']) for f in e['facts']) for e in pending), 'utf8')
    manifest = {'source_sha256': hashlib.sha256((SOURCE/'catalog.json').read_bytes()).hexdigest(),
                'materials': len(rows), 'pending_knowledge': len(pending), 'sheets': (len(rows)+23)//24}
    (OUT / 'baseline.json').write_text(json.dumps(manifest, indent=2), 'utf8')
    print(json.dumps(manifest))


if __name__ == '__main__':
    main()
