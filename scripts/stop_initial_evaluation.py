import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.rehearsal_environment import environment
from beta.db import Job
from sqlalchemy import select
s=environment()
with s() as db:
    for j in db.scalars(select(Job).where(Job.kind=='evaluation',Job.status=='running')):
        j.status='cancelled';j.error='Initial smoke evidence retained; evaluation evidence expanded before full run'
    db.commit()
print('Initial evaluation jobs cancelled; completed evidence retained')
