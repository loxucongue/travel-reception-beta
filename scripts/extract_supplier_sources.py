"""Lossless local source inventory. No customer-facing publication or model calls."""
from __future__ import annotations
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import shutil
from zipfile import ZipFile


def blob(data: bytes, output: Path, extension: str):
    digest = sha256(data).hexdigest()
    name = digest + extension.lower()
    target = output / 'blobs' / name
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        target.write_bytes(data)
    return {'sha256': digest, 'path': str(target), 'bytes': len(data)}


def extract(path: Path, output: Path):
    segments, images, warnings = [], [], []
    if path.suffix.lower() == '.docx':
        from docx import Document
        from docx.table import Table
        from docx.text.paragraph import Paragraph
        document = Document(path)
        # Preserve body order; tables are not appended after all paragraphs.
        for index, child in enumerate(document.element.body):
            if child.tag.endswith('}p'):
                text = Paragraph(child, document).text
                if text.strip(): segments.append({'pointer': f'body/{index}/paragraph', 'text': text})
            elif child.tag.endswith('}tbl'):
                for row, cells in enumerate(Table(child, document).rows):
                    segments.append({'pointer': f'body/{index}/table/row/{row}',
                                     'text': '\t'.join(cell.text for cell in cells.cells)})
        with ZipFile(path) as archive:
            for name in archive.namelist():
                if name.startswith('word/media/') and not name.endswith('/'):
                    images.append({**blob(archive.read(name), output, Path(name).suffix),
                                   'pointer': name, 'location_status': 'unconfirmed'})
        warnings.append('Embedded images retain package identity; visual place and season require review.')
    elif path.suffix.lower() == '.pdf':
        from pypdf import PdfReader
        with path.open('rb') as stream:
            document = PdfReader(stream)
            for index, page in enumerate(document.pages):
                segments.append({'pointer': f'page/{index+1}', 'text': page.extract_text() or ''})
                if not segments[-1]['text'].strip(): warnings.append(f'page/{index+1}: text unavailable; needs visual extraction')
                for image in page.images:
                    images.append({**blob(image.data, output, Path(image.name).suffix),
                                   'pointer': f'page/{index+1}/image/{image.name}', 'location_status': 'unconfirmed'})
    elif path.suffix.lower() == '.xlsx':
        import openpyxl
        formula_book = openpyxl.load_workbook(path, read_only=True, data_only=False)
        values_book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in formula_book:
                for row, cached_row in zip(sheet, values_book[sheet.title]):
                    cells = []
                    for cell, cached_cell in zip(row, cached_row):
                        if cell.value is None: continue
                        cached = cached_cell.value
                        cells.append({'cell': cell.coordinate, 'value': str(cell.value),
                                      'cached_value': None if cached is None else str(cached)})
                    if cells: segments.append({'pointer': f'sheet/{sheet.title}/row/{row[0].row}',
                                               'text': '\t'.join(c['value'] for c in cells), 'cells': cells})
        finally:
            formula_book.close(); values_book.close()
    else:
        raise ValueError('Unsupported original format')
    return segments, images, warnings


def inventory(root: Path, output: Path):
    root, output = root.resolve(), output.resolve()
    if output == root or root in output.parents: raise ValueError('Output must not be inside supplier source tree')
    output.mkdir(parents=True, exist_ok=True)
    records, seen = [], {}
    for path in sorted(root.rglob('*')):
        if not path.is_file() or path.suffix.lower() not in {'.docx', '.pdf', '.xlsx'}: continue
        relative = path.relative_to(root)
        digest = sha256(path.read_bytes()).hexdigest()
        record = {'source_id': 'source-'+digest, 'sha256': digest, 'original_path': str(path),
                  'relative_path': relative.as_posix(), 'supplier_folder': relative.parts[0],
                  'supplier_status': 'folder_hint_requires_review', 'format': path.suffix.lower(),
                  'audience': 'internal_only', 'business_approved': False}
        if digest in seen:
            record.update(status='duplicate_link', duplicate_of=seen[digest])
        else:
            seen[digest] = relative.as_posix()
            source_dir = output/'originals'/digest
            source_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, source_dir/path.name)
            record['backup_path'] = str(source_dir/path.name)
            try:
                extracted = output/'extracted'/f'{digest}.json'
                if extracted.exists():
                    previous = json.loads(extracted.read_text(encoding='utf8'))
                    segments, images, warnings = previous['segments'], previous['images'], previous['warnings']
                else:
                    segments, images, warnings = extract(path, output)
                result = {**record, 'segments': segments, 'images': images, 'warnings': warnings}
                extracted.parent.mkdir(parents=True, exist_ok=True)
                extracted.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf8')
                record.update(status='extracted' if any(s['text'].strip() for s in segments) else 'needs_review',
                              extracted_path=str(extracted), segments=len(segments), images=len(images), warnings=warnings)
            except Exception as exc:
                record.update(status='unparsed', error=f'{type(exc).__name__}: {exc}')
        records.append(record)
    report = {'schema_version': 2, 'root': str(root), 'originals': records,
              'status_counts': dict(Counter(r['status'] for r in records)),
              'format_counts': dict(Counter(r['format'] for r in records)),
              'auxiliary_files': [str(p.relative_to(root)) for p in sorted(root.rglob('*.md'))],
              'publication': 'not imported or approved; extraction only'}
    (output/'manifest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path); parser.add_argument('output', type=Path)
    args = parser.parse_args()
    result = inventory(args.root, args.output)
    print(json.dumps({k: result[k] for k in ('status_counts', 'format_counts')}, ensure_ascii=False))
