"""Verify historical Python runtime hashes without changing a checkout or a gate.

Each trial used the exact bytes of beta/**/*.py in a Windows development
folder. Git stores LF. The reviewed, per-run list reconstructs those bytes
in memory. A mismatch is an error even if a stripped comparison would pass.
This does not test behavior, verify credentials or authorize an evaluation.
"""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

ROOT=Path(__file__).resolve().parents[1]
INDEX=ROOT/'docs/advisor-source-index-20261217.json'
FOLDER=ROOT/'private/advisor-validation-20261217'


def file_digest(files):
    table={k:sha256(v).hexdigest() for k,v in files.items()}
    return sha256(json.dumps(table,sort_keys=True).encode()).hexdigest()


def from_commit(commit):
    if not re.fullmatch('[0-9a-f]{40}',commit):
        raise ValueError('An exact commit is required')
    listing=subprocess.check_output(['git','ls-tree','-r','-z',commit,'--','beta/'],cwd=ROOT)
    names=[]
    for line in listing.split(b'\0'):
        if not line.endswith(b'.py'):
            continue
        meta,name=line.split(b'\t',1)
        mode,kind,oid=meta.split()
        if kind!=b'blob' or mode not in (b'100644',b'100755'):
            raise ValueError('Unexpected source object')
        names.append((oid,name.decode('utf8')))
    if not names:
        raise ValueError('Missing Python sources')
    # Read raw Git objects. No checkout, text converters, filters or imports.
    process=subprocess.run(['git','cat-file','--batch'],cwd=ROOT,
        input=b''.join(k+b'\n' for k,_ in names),stdout=subprocess.PIPE,check=True)
    out={}
    cursor=0
    for key,name in names:
        line_end=process.stdout.index(b'\n',cursor)
        oid,kind,size=process.stdout[cursor:line_end].split()
        if key!=oid or kind!=b'blob' or name in out:
            raise ValueError('Invalid blob in source listing')
        cursor=line_end+1
        out[name]=process.stdout[cursor:cursor+int(size)]
        cursor+=int(size)+1
    if cursor!=len(process.stdout):
        raise ValueError('Incomplete Git response')
    return out


def reconstruct(files,trial):
    if len(files)!=trial['count'] or file_digest(files)!=trial['git_bytes_sha256']:
        raise ValueError('Git bytes differ from the reviewed source tree')
    windows=set(trial['crlf'])
    if (len(windows)!=len(trial['crlf']) or not windows<=files.keys()
            or any(b'\r\n' in data for data in files.values())):
        raise ValueError('Unexpected newline recipe')
    result={name:(content.replace(b'\n',b'\r\n') if name in windows else content)
            for name,content in files.items()}
    if file_digest(result)!=trial['runtime_sha256']:
        raise ValueError('Original execution fingerprint differs')
    return result


def verify(with_local=False):
    rows=json.loads(INDEX.read_text('utf8'))['trials']
    if [q['name'] for q in rows]!=['F','F2','G','G2','G3','H','H2','H3','H4']:
        raise ValueError('Missing or duplicate trials')
    for row in rows:
        files=reconstruct(from_commit(row['commit']),row)
        if with_local:
            source=(FOLDER/row['folder']).resolve()
            if not source.is_relative_to(FOLDER.resolve()):
                raise ValueError('Unexpected evidence location')
            directory=source/'frozen-source'
            binding={p.relative_to(directory).as_posix():p.read_bytes() for p in (directory/'beta').rglob('*.py')}
            if files!=binding:
                raise ValueError('Frozen contents differ from the Git receipt')
            data=json.loads((source/'candidate.json').read_text('utf8'))
            if data['digest']!=row['configuration_sha256']:
                raise ValueError('Unexpected configuration')
            from beta.config import digest
            if digest({k:v for k,v in data.items() if k!='digest'})!=data['digest']:
                raise ValueError('Configuration changed since freeze')
        print(row['name'],row['commit'][:12],len(files),file_digest(files)[:12])


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--with-local',action='store_true',help='Also check the protected local source and candidate files')
    verify(parser.parse_args().with_local)
