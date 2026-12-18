import hashlib
import asyncio
import json
import os
from datetime import datetime, timedelta
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select, func

from beta.auth import issue, verify
from beta.catalog_release import compile_catalog_release, default_configuration, ReceptionConfiguration
from beta.catalog import Catalog
from beta.db import Base, Job, Record, factory, now, public, put
from beta.providers import available, ModelUnavailable, require_authorized_model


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

    def current_contract(release):
        from beta.catalog_release import release_tool_contracts
        try:
            release_tool_contracts(release.payload)
            if release.payload.get('model_spec'):
                require_authorized_model(release.payload['model_spec'])
        except (ValueError, ModelUnavailable) as exc:
            raise HTTPException(409, str(exc))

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
        if kind not in {"draft", "release", "annotation", "candidate", "evaluation", "session", "deployment"}:
            raise HTTPException(404)
        q = select(Record).where(Record.kind == kind)
        if kind in {"session", "annotation"} and actor.payload["role"] == "annotator":
            q = q.where(Record.owner == actor.id)
        return [public(r) for r in db.scalars(q.order_by(Record.created_at.desc()).limit(200))]

    @app.post("/api/drafts")
    def draft(actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        catalog = put(db, "catalog", Catalog().model_dump(mode="json"), owner=actor.id)
        r = put(db, "draft", default_configuration(catalog.id), owner=actor.id)
        db.commit()
        return public(r)

    class Edit(BaseModel):
        revision: int
        data: dict

    @app.put("/api/drafts/{id}")
    def edit(id: str, body: Edit, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        r = db.scalar(select(Record).where(Record.id == id, Record.kind == "draft").with_for_update())
        if not r:
            raise HTTPException(404)
        if r.revision != body.revision:
            raise HTTPException(409, "Draft changed; reload before saving")
        try:
            r.payload = ReceptionConfiguration.model_validate(body.data).model_dump(mode="json")
        except ValueError as exc:
            raise HTTPException(422, str(exc))
        r.revision += 1
        db.commit()
        return public(r)

    @app.post("/api/drafts/{id}/compile")
    def compile(id: str, trial:bool=False, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        draft = record(db, id, "draft")
        catalog = record(db, draft.payload["catalog_id"], "catalog")
        try:
            snapshot = compile_catalog_release(draft.payload, catalog.payload, trial=trial)
        except (ValueError, ModelUnavailable) as exc:
            raise HTTPException(422, str(exc))
        r = put(db, "release", snapshot, owner=actor.id)
        db.commit()
        return public(r)

    @app.post("/api/releases/{id}/publish")
    def publish(id: str, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        release = record(db, id, "release")
        current_contract(release)
        if release.payload.get('schema_version') != 2 or release.payload.get('trial_only'):
            raise HTTPException(409, 'Publish requires a reviewed, recompiled catalogue release')
        if release.payload.get('candidate_id'):
            candidate = record(db, release.payload['candidate_id'], 'candidate')
            if candidate.payload.get('status') != 'approved':
                raise HTTPException(409, 'Learning candidate has not been reviewed')
        results = list(db.scalars(select(Record).where(Record.kind == "evaluation", Record.owner == id)))
        from beta.evaluation_acceptance import reviewed_pass
        if not any(reviewed_pass(db,r) and r.payload.get("digest") == release.payload["digest"]
                   and r.payload.get("candidate_id") == release.payload.get("candidate_id") for r in results):
            raise HTTPException(409, "No passing evaluation for this exact release")
        r = put(db, "deployment", {"release_id": id, "digest": release.payload["digest"], "reviewer": actor.id}, owner=actor.id)
        db.commit()
        return public(r)

    from beta.learning import Improvement

    @app.get('/api/candidates/{id}/comparison')
    def candidate_comparison(id:str,actor=Depends(user),db=Depends(db_session)):
        require(actor,{'admin','reviewer'})
        candidate=record(db,id,'candidate')
        annotation=record(db,candidate.owner,'annotation')
        from beta.learning import improvement_review, annotation_mode, learning_context
        if not candidate.payload.get('proposal'):raise HTTPException(409,'Candidate has no proposed change')
        try:
            view=improvement_review(annotation.payload['snapshot']['release']['data'],Improvement.model_validate(candidate.payload['proposal']),
                mode=annotation_mode(annotation.payload))
            evidence = learning_context(annotation.payload)
        except ValueError as exc:raise HTTPException(422,str(exc))
        return {'candidate_id':id,'revision':candidate.revision,**view,
                'evidence':evidence}

    class CandidateRevision(BaseModel):
        model_config=ConfigDict(extra='forbid')
        revision: int
        proposal: Improvement
        reason: str=Field(min_length=10,max_length=2000)

    @app.post('/api/candidates/{id}/revise')
    def revise_candidate(id:str,body:CandidateRevision,actor=Depends(user),db=Depends(db_session)):
        require(actor,{'admin','reviewer'})
        original=record(db,id,'candidate');db.refresh(original,with_for_update=True)
        if original.revision!=body.revision:raise HTTPException(409,'Candidate changed; reload before revising')
        if original.payload.get('status') not in ('awaiting_evaluation','evaluation_required','review_required'):
            raise HTTPException(409,'Resolve conflicts or select an unpublished current candidate')
        annotation=record(db,original.owner,'annotation')
        from beta.learning import validate_improvement
        try:validate_improvement(body.proposal,annotation.payload)
        except ValueError as exc:raise HTTPException(422,str(exc))
        revised=put(db,'candidate',{'annotation_id':annotation.id,'status':'awaiting_evaluation',
            'proposal':body.proposal.model_dump(),'base_digest':annotation.payload['snapshot']['release']['data']['digest'],
            'revised_from':original.id,'revision_reason':body.reason,'reviser':actor.id},owner=annotation.id)
        original.payload={**original.payload,'status':'superseded','superseded_by':revised.id};original.revision+=1
        db.add(Job(kind='candidate_check',dedup_key='check:'+revised.id,owner=revised.id,payload={}))
        put(db,'audit',{'action':'candidate_revised','source':original.id,'target':revised.id,'reason':body.reason},owner=actor.id)
        db.commit();return public(revised)

    @app.post('/api/candidates/{id}/approve')
    def approve_candidate(id: str, actor=Depends(user), db=Depends(db_session)):
        require(actor, {'admin', 'reviewer'})
        c = record(db, id, 'candidate')
        db.refresh(c, with_for_update=True)
        if c.payload.get('status')=='superseded':raise HTTPException(409,'Candidate was replaced; review the new version')
        if not c.payload.get('trial_release_id'):
            raise HTTPException(409, 'Candidate has no trial version; development or conflict review required')
        trial = record(db, c.payload['trial_release_id'], 'release')
        current_contract(trial)
        evaluations = list(db.scalars(select(Record).where(Record.kind == 'evaluation', Record.owner == trial.id)))
        from beta.evaluation_acceptance import reviewed_pass
        if not any(reviewed_pass(db,e) and e.payload.get('digest') == trial.payload['digest']
                   and e.payload.get('candidate_id') == id for e in evaluations):
            raise HTTPException(409, 'Exact trial evaluation and business review must pass first')
        config = json.loads(json.dumps(trial.payload['config']))
        for method in config.get('scoped_methods', {}).values():
            if method['status'] == 'candidate':
                method['status'] = 'approved'
        try:
            compiled = compile_catalog_release(config, trial.payload['catalog'])
        except (ValueError, ModelUnavailable) as exc:
            raise HTTPException(409, str(exc))
        approved = put(db, 'release', {**compiled, 'candidate_id': id, 'approved_from_trial': trial.id}, owner=actor.id)
        c.payload = {**c.payload, 'approved_release_id': approved.id}
        c.payload = {**c.payload, 'status':'approved', 'reviewer':actor.id}
        put(db, 'audit', {'action':'candidate_approved','target':id},owner=actor.id)
        db.commit()
        return public(c)

    @app.post("/api/releases/{id}/evaluate")
    def start_evaluation(id: str, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        current_contract(record(db, id, "release"))
        from beta.providers import Provider, ModelUnavailable
        try:
            Provider(record(db, id, "release").payload["config"]["provider"])
        except ModelUnavailable as exc:
            raise HTTPException(409, str(exc))
        from beta.db import uid
        release=record(db,id,'release')
        candidate_id=release.payload.get('candidate_id')
        payload={'release_id':id}
        if candidate_id: payload['candidate_id']=candidate_id
        j = Job(kind="evaluation", dedup_key="eval:" + uid(), owner=actor.id, payload=payload)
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

    class EvaluationApproval(BaseModel):
        model_config = ConfigDict(extra='forbid')
        revision: int = Field(ge=1)

    @app.post("/api/evaluations/{id}/approve")
    def approve_evaluation(id: str, body: EvaluationApproval, actor=Depends(user), db=Depends(db_session)):
        require(actor, {"admin", "reviewer"})
        r = record(db, id, "evaluation")
        db.refresh(r, with_for_update=True)
        if r.revision != body.revision:
            raise HTTPException(409, 'Evaluation changed; reload before approval')
        if r.payload.get('business_review') == 'approved':
            raise HTTPException(409, 'Evaluation already approved')
        from beta.evaluation_acceptance import reviewed_metrics
        try:metrics=reviewed_metrics(db,r)
        except ValueError as exc:raise HTTPException(409,str(exc))
        p = {**r.payload,**metrics}
        if not p.get("complete_suite") or not p.get("held_out_completed") or p.get("critical_failures", 1) or p.get("acceptance_rate", 0) < 0.9:
            raise HTTPException(409, "Evaluation does not meet release threshold")
        if p.get('candidate_id'):
            candidate=record(db,p['candidate_id'],'candidate')
            variants=candidate.payload['proposal'].get('validation_variants',[])
            ids={'annotated-original',*(f'candidate-{v["kind"]}-{i}' for i,v in enumerate(variants))}
            required={(case_id,repeat) for case_id in ids for repeat in range(3)}
            cases=[c for c in p.get('cases',[]) if c['case_id'] in ids]
            actual={(c['case_id'],c['repeat']) for c in cases}
            if actual!=required or len(cases)!=len(required):
                raise HTTPException(409,'Candidate original and variant coverage is incomplete')
            for case in cases:
                verdict=case.get('human_assessment') or case.get('model_assessment') or {}
                if case.get('failure') or not verdict.get('acceptable') or verdict.get('critical_failure'):
                    raise HTTPException(409,'Candidate original or variant still fails')
            base_id=candidate.payload.get('base_release_id')
            if r.owner!=base_id:
                base=record(db,base_id,'release')
                baselines=db.scalars(select(Record).where(Record.kind=='evaluation',Record.owner==base_id))
                if not any(b.payload.get('candidate_id')==candidate.id and b.payload.get('digest')==base.payload['digest']
                           and b.payload.get('complete_suite') and b.payload.get('suite_digest')==p.get('suite_digest')
                           and b.payload.get('business_time')==p.get('business_time')
                           and b.payload.get('judge_provider')==p.get('judge_provider') for b in baselines):
                    raise HTTPException(409,'Matching complete baseline comparison required')
        put(db, 'audit', {'action':'evaluation_approved','target':id,
            'source_revision':r.revision,'digest':p.get('digest'),
            'acceptance_rate':p.get('acceptance_rate'),
            'critical_failures':p.get('critical_failures')}, owner=actor.id)
        r.payload = {**p, "eligible": True, "business_review": "approved", "reviewer": actor.id,
                     "model_assessment_only": False}
        r.revision += 1
        db.commit()
        return public(r)

    class NewSession(BaseModel):
        release_id: str
        mode: str
        trip_id: str|None=None
        market: str = ''
        entry_id: str = ''

    @app.post("/api/sessions")
    def new_session(body: NewSession, actor=Depends(user), db=Depends(db_session)):
        release = record(db, body.release_id, "release")
        current_contract(release)
        if body.mode not in release.payload["config"]["modes"]:
            raise HTTPException(422, "Unknown mode")
        from beta.reception_entry import entry_fields
        try:
            entry = entry_fields(release.payload, body.mode, body.market, body.entry_id)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        from beta.domain import Customer,TripNeeds
        if body.trip_id:
            trip=record(db,body.trip_id,'trip')
            if trip.owner!=actor.id and actor.payload['role']=='annotator':raise HTTPException(403)
        else:
            customer=put(db,'customer',Customer().model_dump(mode='json'),owner=actor.id)
            trip=put(db,'trip',TripNeeds(customer_id=customer.id).model_dump(mode='json'),owner=actor.id)
            customer.payload={**customer.payload,'trip_ids':[trip.id]}
        r = put(db, "session", {"release_id": release.id, "mode": body.mode, "needs": {},'trip_id':trip.id,
            **entry}, owner=actor.id)
        trip.payload={**trip.payload,'conversation_ids':[*trip.payload['conversation_ids'],r.id]}
        db.commit()
        return public(r)

    def own_session(db, id, actor):
        r = record(db, id, "session")
        if r.owner != actor.id and actor.payload["role"] == "annotator":
            raise HTTPException(403)
        return r

    from beta.advisor_desk import register as register_advisor_desk
    register_advisor_desk(app,user,db_session,own_session,require,record,current_contract)

    class OperatorAction(BaseModel):
        model_config=ConfigDict(extra='forbid')
        action: str = Field(pattern='^(takeover|advisor_reply|advisor_supplement|resume_ai)$')
        content: str = Field('',max_length=10000)
        revision: int = Field(ge=1)
        request_id: str = Field(pattern=r'^[a-zA-Z0-9_-]{8,64}$')

    @app.post('/api/sessions/{id}/operator')
    def operator_action(id:str,body:OperatorAction,actor=Depends(user),db=Depends(db_session)):
        require(actor,('admin','reviewer'))
        s=own_session(db,id,actor)
        current_contract(record(db,s.payload['release_id'],'release'))
        from beta.human_control import operate
        try:result=operate(db,s,actor.id,body.model_dump())
        except ValueError as exc:raise HTTPException(409,str(exc))
        db.commit()
        return result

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
        current_contract(record(db, s.payload['release_id'], 'release'))
        from beta.business_clock import business_now
        from beta.customer_events import receive_customer
        m = receive_customer(db, s, body.content, business_now().isoformat())
        job = Job(kind="reception", dedup_key=key, owner=id, payload={"revision": s.revision, "message_id": m.id})
        if s.payload.get('handoff'):
            job.status='completed';job.result={'sent':False,'held_for_advisor':True,'reason':'human_control'}
        db.add(job)
        db.commit()
        return {"job_id": job.id}

    @app.get("/api/sessions/{id}/events")
    def events(id: str, actor=Depends(user), db=Depends(db_session)):
        own_session(db, id, actor)
        return [public(r) for r in db.scalars(select(Record).where(Record.owner == id, Record.kind.in_(["message", "tool", "progress"])).order_by(Record.created_at, Record.id))]

    @app.get("/api/sessions/{id}/activity")
    def session_activity(id: str, actor=Depends(user), db=Depends(db_session)):
        """Read persisted execution state after reload; never create/retry work."""
        own_session(db, id, actor)
        jobs = select(Job).where(Job.owner == id, Job.kind.in_(['reception', 'followup']))
        job = db.scalar(jobs.where(Job.status.in_(['queued', 'running'])).order_by(Job.created_at.desc(), Job.id.desc()).limit(1))
        if job is None:
            job = db.scalar(jobs.where(Job.status.in_(['completed', 'failed', 'cancelled', 'interrupted'])).order_by(Job.created_at.desc(), Job.id.desc()).limit(1))
        return {'job': {'id': job.id, 'status': job.status, 'result': job.result, 'error': job.error} if job else None}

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
        if m.owner != s.id or m.payload["role"] != "assistant" or m.payload.get('actor')=='advisor':
            raise HTTPException(422, "Choose an assistant response")
        release = record(db, s.payload["release_id"], "release")
        if not set(body.route_ids)<={e['id'] for e in release.payload['catalog']['entities']}:
            raise HTTPException(422,'Annotation route is outside this conversation release')
        if not set(body.scope)<={name for e in release.payload['catalog']['entities'] if e['kind']=='destination' for name in e['names'].values()}:
            raise HTTPException(422,'Annotation destination is outside this release')
        frozen = [public(r) for r in db.scalars(select(Record).where(Record.owner == s.id, Record.kind.in_(["message", "tool", "need_change", "communication_change", "progress", "model_call", "decision_start"])).order_by(Record.created_at,Record.id))]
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
    from beta.console_api import install as install_console
    install_console(app,user,db_session)
    return app
