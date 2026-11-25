import hashlib
import asyncio
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ConfigDict, model_validator
from sqlalchemy import select, func

from beta.auth import issue, verify
from beta.config import compile_release, seed_config
from beta.db import Base, Job, Record, factory, now, public, put
from beta.providers import available


def create_app(url=None):
    if not os.environ.get("DATABASE_URL") and not url:
        Path("data").mkdir(exist_ok=True)
    engine, sessions = factory(url)
    app = FastAPI(title="Travel reception rehearsal", docs_url=None, redoc_url=None)
    app.state.sessions = sessions

    def db_session():
        with sessions() as db:
            yield db

    def user(request: Request, db=Depends(db_session)):
        token = request.cookies.get("beta_session", "")
        login = db.get(Record, hashlib.sha256(token.encode()).hexdigest()) if token else None
        if not login or login.kind != "login" or datetime.fromisoformat(login.payload["expires"]) < now():
            raise HTTPException(401, "Please sign in")
        actor = db.get(Record, login.owner)
        if not actor or actor.kind != "user" or actor.payload.get("disabled"):
            raise HTTPException(401)
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            expected = os.environ.get("PUBLIC_ORIGIN", "http://localhost:5173")
            if request.headers.get("origin") != expected:
                raise HTTPException(403, "Invalid request origin")
        return actor

    def require(actor, roles):
        if actor.payload["role"] not in roles:
            raise HTTPException(403, "Role not permitted")

    def record(db, id, kind):
        r = db.get(Record, id)
        if not r or r.kind != kind:
            raise HTTPException(404, "Not found")
        return r

    @app.get("/api/health")
    def health(db=Depends(db_session)):
        db.execute(select(Record.id).limit(1))
        return {"ready": True, "rehearsal_only": True, "version": os.environ.get("RELEASE_SHA", "development")}

    class Login(BaseModel):
        username: str = Field(max_length=100)
        password: str = Field(max_length=200)

    @app.post("/api/login")
    def login(body: Login, request: Request, response: Response, db=Depends(db_session)):
        if request.headers.get("origin") != os.environ.get("PUBLIC_ORIGIN", "http://localhost:5173"):
            raise HTTPException(403)
        fingerprint = hashlib.sha256((body.username + ":" + (request.client.host if request.client else "unknown")).encode()).hexdigest()
        attempts = db.scalar(select(func.count()).select_from(Record).where(Record.kind == "login_failure", Record.owner == fingerprint, Record.created_at > now() - timedelta(minutes=10)))
        if attempts >= 8:
            raise HTTPException(429, "Too many attempts; wait 10 minutes")
        actor = db.scalar(select(Record).where(Record.kind == "user", Record.owner == body.username))
        if not actor or actor.payload.get("disabled") or not verify(body.password, actor.payload["password"]):
            put(db, "login_failure", {}, owner=fingerprint)
            db.commit()
            raise HTTPException(401, "Invalid credentials")
        token = issue(db, actor)
        db.commit()
        response.set_cookie("beta_session", token, httponly=True, samesite="strict", secure=os.environ.get("COOKIE_SECURE", "true") == "true", path=os.environ.get("COOKIE_PATH", "/"), max_age=28800)
        return {"username": actor.owner, "role": actor.payload["role"]}

    @app.post("/api/logout")
    def logout(request: Request, response: Response, actor=Depends(user), db=Depends(db_session)):
        entry = db.get(Record, hashlib.sha256(request.cookies["beta_session"].encode()).hexdigest())
        db.delete(entry)
        db.commit()
        response.delete_cookie("beta_session", path=os.environ.get("COOKIE_PATH", "/"))
        return {"ok": True}

    @app.get("/api/me")
    def me(actor=Depends(user)):
        return {"username": actor.owner, "role": actor.payload["role"], "providers": available()}

    @app.get("/api/records/{kind}")
    def listing(kind: str, actor=Depends(user), db=Depends(db_session)):
        if kind not in {"knowledge", "draft", "release", "annotation", "candidate", "evaluation", "session", "deployment"}:
            raise HTTPException(404)
        q = select(Record).where(Record.kind == kind)
        if kind in {"session", "annotation"} and actor.payload["role"] == "annotator":
            q = q.where(Record.owner == actor.id)
        return [public(r) for r in db.scalars(q.order_by(Record.created_at.desc()).limit(200))]

    @app.post("/api/drafts")
    def draft(actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        r = put(db, "draft", seed_config(), owner=actor.id)
        db.commit()
        return public(r)

    class Edit(BaseModel):
        revision: int
        data: dict

    @app.put("/api/drafts/{id}")
    def edit(id: str, body: Edit, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        from beta.config import Release
        r = db.scalar(select(Record).where(Record.id == id, Record.kind == "draft").with_for_update())
        if not r:
            raise HTTPException(404)
        if r.revision != body.revision:
            raise HTTPException(409, "Draft changed; reload before saving")
        try:
            r.payload = Release.model_validate(body.data).model_dump()
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        r.revision += 1
        db.commit()
        return public(r)

    @app.post("/api/drafts/{id}/compile")
    def compile(id: str, trial:bool=False, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        draft = record(db, id, "draft")
        knowledge = [public(record(db, k, "knowledge")) for k in draft.payload["knowledge_ids"]]
        routes=[public(record(db,k,'route')) for k in draft.payload.get('route_ids',[])]
        material_ids={k for r in routes for k in r['data']['material_ids']}
        offer_ids={k for r in routes for k in r['data']['offer_ids']}
        scenario_ids={k for r in routes for k in r['data'].get('scenario_ids',[])}
        children={kind:[public(r) for r in db.scalars(select(Record).where(Record.kind==kind)) if r.payload['id'] in ids]
                  for kind,ids in [('material',material_ids),('offer',offer_ids),('scenario',scenario_ids)]}
        try:
              snapshot = compile_release(draft.payload, knowledge,routes,materials=children['material'],offers=children['offer'],scenarios=children['scenario'],trial=trial)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        r = put(db, "release", snapshot, owner=actor.id)
        db.commit()
        return public(r)

    @app.post("/api/releases/{id}/publish")
    def publish(id: str, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        release = record(db, id, "release")
        # Trial inspection must never bypass source/route approval just because
        # an evaluator liked its answers.
        if any(r['data'].get('status')!='reviewed' for r in release.payload.get('routes',[])):
            raise HTTPException(409,'Trial route data must be reviewed and recompiled before publication')
        if any(o['data'].get('status')!='approved' for o in release.payload.get('offers',[])):
            raise HTTPException(409,'Trial prices must be reviewed and recompiled before publication')
        if release.payload.get('candidate_id'):
            candidate = record(db, release.payload['candidate_id'], 'candidate')
            if candidate.payload.get('status') != 'approved':
                raise HTTPException(409, 'Learning candidate has not been reviewed')
        results = list(db.scalars(select(Record).where(Record.kind == "evaluation", Record.owner == id)))
        if not any(r.payload.get("eligible") is True and r.payload.get("digest") == release.payload["digest"] for r in results):
            raise HTTPException(409, "No passing evaluation for this exact release")
        r = put(db, "deployment", {"release_id": id, "digest": release.payload["digest"], "reviewer": actor.id}, owner=actor.id)
        db.commit()
        return public(r)

    @app.post('/api/candidates/{id}/approve')
    def approve_candidate(id: str, actor=Depends(user), db=Depends(db_session)):
        require(actor, {'admin', 'reviewer'})
        c = record(db, id, 'candidate')
        if not c.payload.get('trial_release_id'):
            raise HTTPException(409, 'Candidate has no trial version; development or conflict review required')
        evaluations = list(db.scalars(select(Record).where(Record.kind == 'evaluation', Record.owner == c.payload['trial_release_id'])))
        if not any(e.payload.get('eligible') for e in evaluations):
            raise HTTPException(409, 'Trial evaluation and business review must pass first')
        for item in db.scalars(select(Record).where(Record.kind=='knowledge',Record.payload['candidate_id'].as_string()==id)):
            if item.payload.get('status')!='candidate':continue
            put(db,'document_history',{'document_id':item.id,'revision':item.revision,'data':item.payload},owner=item.owner)
            item.payload={**item.payload,'status':'approved','reviewer':actor.id}
            item.revision+=1
        c.payload = {**c.payload, 'status':'approved', 'reviewer':actor.id}
        put(db, 'audit', {'action':'candidate_approved','target':id},owner=actor.id)
        db.commit()
        return public(c)

    @app.post("/api/releases/{id}/evaluate")
    def start_evaluation(id: str, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        record(db, id, "release")
        from beta.providers import Provider, ModelUnavailable
        try:
            Provider(record(db, id, "release").payload["config"]["provider"])
        except ModelUnavailable as exc:
            raise HTTPException(409, str(exc))
        from beta.db import uid
        j = Job(kind="evaluation", dedup_key="eval:" + uid(), owner=actor.id, payload={"release_id": id})
        db.add(j)
        db.commit()
        return {"job_id": j.id}

    class CaseReview(BaseModel):
        model_config = ConfigDict(extra='forbid')
        revision: int
        case_id: str
        repeat: int = Field(ge=0,le=2)
        acceptable: bool
        critical_failure: bool
        reason: str = Field(min_length=10,max_length=3000)

    @app.post('/api/evaluations/{id}/cases/review')
    def review_evaluation_case(id:str,body:CaseReview,actor=Depends(user),db=Depends(db_session)):
        require(actor,{'admin','reviewer'})
        r=record(db,id,'evaluation')
        db.refresh(r,with_for_update=True)
        if r.revision!=body.revision:raise HTTPException(409,'Evaluation changed; reload before reviewing')
        if r.payload.get('business_review')=='approved':raise HTTPException(409,'Approved evaluation is immutable; run a new evaluation')
        if body.acceptable and body.critical_failure:raise HTTPException(422,'Critical failures cannot be acceptable')
        p=json.loads(json.dumps(r.payload));cases=p.get('cases',[])
        matches=[c for c in cases if c['case_id']==body.case_id and c['repeat']==body.repeat]
        if len(matches)!=1:raise HTTPException(404,'Case not found')
        case=matches[0]
        if case.get('failure') or not case.get('dialogue') or not case.get('model_assessment'):
            raise HTTPException(409,'Incomplete or failed execution must be rerun; cannot approve missing evidence')
        review=put(db,'evaluation_review',{'case_id':body.case_id,'repeat':body.repeat,'previous':case.get('human_assessment'),
            'acceptable':body.acceptable,'critical_failure':body.critical_failure,'reason':body.reason,'reviewer':actor.id,'source_revision':r.revision},owner=id)
        case['human_assessment']={'acceptable':body.acceptable,'critical_failure':body.critical_failure,'reason':body.reason,'reviewer':actor.id,'review_id':review.id}
        p.setdefault('automatic_acceptance_rate',p.get('acceptance_rate'))
        p.setdefault('automatic_critical_failures',p.get('critical_failures'))
        effective=[c.get('human_assessment') or c.get('model_assessment') or {} for c in cases]
        p['acceptance_rate']=sum(bool(v.get('acceptable') and not c.get('failure')) for c,v in zip(cases,effective))/max(1,len(cases))
        p['critical_failures']=sum(bool(c.get('failure') or v.get('critical_failure')) for c,v in zip(cases,effective))
        p['eligible']=False;p['business_review']='pending';p['human_reviewed_cases']=sum(bool(c.get('human_assessment')) for c in cases)
        r.payload=p;r.revision+=1;db.commit();return public(r)

    @app.post("/api/evaluations/{id}/approve")
    def approve_evaluation(id: str, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        r = record(db, id, "evaluation")
        p = r.payload
        if not p.get("complete_suite") or not p.get("held_out_completed") or p.get("critical_failures", 1) or p.get("acceptance_rate", 0) < 0.9:
            raise HTTPException(409, "Evaluation does not meet release threshold")
        r.payload = {**p, "eligible": True, "business_review": "approved", "reviewer": actor.id}
        db.commit()
        return public(r)

    class NewSession(BaseModel):
        release_id: str
        mode: str
        trip_id: str|None=None

    @app.post("/api/sessions")
    def new_session(body: NewSession, actor=Depends(user), db=Depends(db_session)):
        release = record(db, body.release_id, "release")
        if body.mode not in release.payload["config"]["modes"]:
            raise HTTPException(422, "Unknown mode")
        from beta.domain import Customer,TripNeeds
        if body.trip_id:
            trip=record(db,body.trip_id,'trip')
            if trip.owner!=actor.id and actor.payload['role']=='annotator':raise HTTPException(403)
        else:
            customer=put(db,'customer',Customer(language=release.payload['config']['modes'][body.mode]['language']).model_dump(mode='json'),owner=actor.id)
            trip=put(db,'trip',TripNeeds(customer_id=customer.id).model_dump(mode='json'),owner=actor.id)
            customer.payload={**customer.payload,'trip_ids':[trip.id]}
        r = put(db, "session", {"release_id": release.id, "mode": body.mode, "needs": {},'trip_id':trip.id}, owner=actor.id)
        trip.payload={**trip.payload,'conversation_ids':[*trip.payload['conversation_ids'],r.id]}
        db.commit()
        return public(r)

    def own_session(db, id, actor):
        r = record(db, id, "session")
        if r.owner != actor.id and actor.payload["role"] == "annotator":
            raise HTTPException(403)
        return r

    class Message(BaseModel):
        content: str = Field(min_length=1, max_length=10000)
        request_id: str = Field(pattern=r"^[a-zA-Z0-9_-]{8,64}$")

    @app.post("/api/sessions/{id}/messages")
    def message(id: str, body: Message, actor=Depends(user), db=Depends(db_session)):
        s = own_session(db, id, actor)
        db.refresh(s, with_for_update=True)
        key = f"turn:{id}:{body.request_id}"
        previous = db.scalar(select(Job).where(Job.dedup_key == key))
        if previous:
            return {"job_id": previous.id}
        for job in db.scalars(select(Job).where(Job.owner == id, Job.status.in_(["queued", "running", "scheduled"]))):
            job.status = "cancelled"
        s.revision += 1
        s.payload = {**s.payload, "followup": None}
        m = put(db, "message", {"role": "user", "content": body.content, "revision": s.revision}, owner=id)
        job = Job(kind="reception", dedup_key=key, owner=id, payload={"revision": s.revision, "message_id": m.id})
        db.add(job)
        db.commit()
        return {"job_id": job.id}

    @app.get("/api/sessions/{id}/events")
    def events(id: str, actor=Depends(user), db=Depends(db_session)):
        own_session(db, id, actor)
        return [public(r) for r in db.scalars(select(Record).where(Record.owner == id, Record.kind.in_(["message", "tool", "progress"])).order_by(Record.created_at, Record.id))]

    @app.get("/api/jobs/{id}")
    def job_status(id: str, actor=Depends(user), db=Depends(db_session)):
        job = db.get(Job, id)
        if not job:
            raise HTTPException(404)
        if job.kind == "reception":
            own_session(db, job.owner, actor)
        elif actor.payload["role"] == "annotator":
            raise HTTPException(403)
        return {"id": job.id, "status": job.status, "result": job.result, "error": job.error}

    @app.get("/api/jobs/{id}/stream")
    def stream_job(id: str, actor=Depends(user), db=Depends(db_session)):
        job_status(id, actor, db)
        async def generate():
            previous = None
            for _ in range(600):
                with sessions() as session_db:
                    j = session_db.get(Job, id)
                    payload = {"id": j.id, "status": j.status, "result": j.result, "error": j.error}
                value = json.dumps(payload, ensure_ascii=False)
                if value != previous:
                    yield "data: " + value + "\n\n"
                    previous = value
                if j.status not in ("queued", "running"):
                    return
                await asyncio.sleep(0.3)
        return StreamingResponse(generate(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    class Price(BaseModel):
        model_config = ConfigDict(extra='forbid')
        amount: float = Field(gt=0, allow_inf_nan=False)
        currency: str = Field(pattern='^(CNY|TWD|USD)$')
        group_type: str = Field(pattern='^(private|shared)$')
        min_people: int = Field(ge=1,le=100)
        max_people: int = Field(ge=1,le=100)
        valid_from: str
        valid_until: str
        excluded_dates: list[str] = []
        conditions: str = Field(min_length=1,max_length=2000)
        requires_confirmation: bool = True

        @model_validator(mode='after')
        def dates(self):
            from datetime import date
            if self.min_people>self.max_people or date.fromisoformat(self.valid_from)>date.fromisoformat(self.valid_until):
                raise ValueError('Invalid price range')
            for d in self.excluded_dates:date.fromisoformat(d)
            return self

    class Knowledge(BaseModel):
        model_config = ConfigDict(extra='forbid')
        title: str = Field(min_length=1, max_length=200)
        content: str = Field(min_length=1, max_length=20000)
        type: str = Field(pattern="^(fact|case|material|itinerary_module|price)$")
        destinations: list[str]
        source: str = Field(min_length=1, max_length=2000)
        route_ids: list[str] = Field(default_factory=list)
        replaces_facts: dict[str, list[str]] = Field(default_factory=dict)
        valid_from: str | None = None
        valid_until: str | None = None
        price: Price | None = None
        days: int | None = Field(None,ge=1,le=60)

        @model_validator(mode='after')
        def required_fields(self):
            if self.type=='price' and self.price is None:
                raise ValueError('Price data required')
            if self.type=='itinerary_module' and self.days is None:
                raise ValueError('Known module duration required')
            return self

    @app.post("/api/knowledge")
    def knowledge(body: Knowledge, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        r = put(db, "knowledge", {**body.model_dump(), "status": "candidate"}, owner=actor.id)
        db.commit()
        return public(r)

    @app.post("/api/knowledge/{id}/approve")
    def approve_knowledge(id: str, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        r = record(db, id, "knowledge")
        if r.payload.get("import_raw"):
            raise HTTPException(409, "Raw import must first be separated into facts and methods")
        r.payload = {**r.payload, "status": "approved", "reviewer": actor.id}
        r.revision += 1
        put(db, "audit", {"action": "knowledge_approved", "target": id}, owner=actor.id)
        db.commit()
        return public(r)

    class Annotation(BaseModel):
        session_id: str
        message_id: str
        rating: str = Field(pattern="^(good|problem)$")
        reason: str = Field(min_length=1, max_length=2000)
        expected: str = Field(max_length=2000)
        scope: list[str]
        route_ids: list[str] = Field(default_factory=list)

    @app.post("/api/annotations")
    def annotate(body: Annotation, actor=Depends(user), db=Depends(db_session)):
        s = own_session(db, body.session_id, actor)
        m = record(db, body.message_id, "message")
        if m.owner != s.id or m.payload["role"] != "assistant":
            raise HTTPException(422, "Choose an assistant response")
        release = record(db, s.payload["release_id"], "release")
        if not set(body.route_ids)<={r['data']['id'] for r in release.payload.get('routes',[])}:
            raise HTTPException(422,'Annotation route is outside this conversation release')
        if not set(body.scope)<=set(release.payload['config']['destinations']):
            raise HTTPException(422,'Annotation destination is outside this release')
        frozen = [public(r) for r in db.scalars(select(Record).where(Record.owner == s.id, Record.kind.in_(["message", "tool", "need_change"])).order_by(Record.created_at,Record.id))]
        trip=db.get(Record,s.payload['trip_id']) if s.payload.get('trip_id') else None
        snapshot={"events":frozen,"session":public(s),"release":public(release),
            'trip_at_annotation':public(trip) if trip else None,
            'state_timing':'annotation_time; use need_change history to reconstruct earlier decisions'}
        # Contacts are intentionally absent: learning needs the travel context,
        # not private customer identity or authentication material.
        r = put(db, "annotation", {**body.model_dump(), "snapshot": snapshot}, owner=actor.id)
        db.add(Job(kind="learning", dedup_key="learn:" + r.id, owner=r.id, payload={}))
        db.commit()
        return public(r)

    from beta.domain_api import install
    install(app,user,db_session)
    return app
