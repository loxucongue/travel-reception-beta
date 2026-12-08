"""Temporary isolated acceptance identity; never changes an operator account.

JSON via stdin keeps the password out of shell arguments and process listings.
"""
import json
import sys
from sqlalchemy import select
from beta.auth import password_hash
from beta.db import Record, Job, factory, put


def main(data):
    assert data['username'].startswith('console-canary-20261208-')
    _,sessions=factory()
    with sessions() as db:
        user=db.scalar(select(Record).where(Record.kind=='user',Record.owner==data['username']))
        if data['action']=='create':
            assert user is None
            user=put(db,'user',{'role':'admin','password':password_hash(data['password']),
                                'acceptance_only':True},owner=data['username'])
        elif data['action']=='close':
            assert user and user.payload.get('acceptance_only')
            user.payload={**user.payload,'disabled':True};user.revision+=1
            for login in db.scalars(select(Record).where(Record.kind=='login',Record.owner==user.id)):db.delete(login)
            # Retain evidence but remove this identity's isolated rehearsal objects
            # from ordinary working lists. Never touch the imported business base.
            for record in db.scalars(select(Record).where(Record.owner==user.id)):
                if record.kind=='session':
                    for job in db.scalars(select(Job).where(Job.owner==record.id,Job.status.in_(['queued','scheduled','waiting_response']))):
                        job.status='cancelled';job.error='Isolated acceptance session closed'
                if record.kind in ('catalog','draft','release','session','customer','trip'):
                    record.kind='retired_'+record.kind
            for record in db.scalars(select(Record).where(Record.kind=='source_batch')):
                if record.payload.get('author')==user.id:record.kind='retired_source_batch'
        else:raise ValueError('Unsupported action')
        db.commit();return {'id':user.id,'disabled':user.payload.get('disabled',False)}


if __name__=='__main__':print(json.dumps(main(json.load(sys.stdin))))
