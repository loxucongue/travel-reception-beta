import json
from datetime import date, datetime

from sqlalchemy import select

from beta.db import Job, Record, put


SPECS = {
 "plan_routes": ("核对多个完整线路组合是否放得进假期，列出已知游览天数、来源和交通待确认项。不会把线路裁剪成已售新产品，不修改客户选线、不预订。",{'route_ids':'array','days':'integer'}),
 "search_route": ("按当前问题检索一条线路内的少量相关事实；适合答疑，不需每次读取整套介绍。返回原文、适用条件及来源。",{"route_id":"string","query":"string"}),
 "quote_route": ("按当前线路价格版本核算参考团费。date只接收明确的YYYY-MM-DD；日期未定用空串，返回适用区间而非擅自选一天。party_size与children必须是实际人数。special_period区分客人明确询问节假日、普通日或尚不明确。", {"route_id":"string","date":"string","party_size":"integer","service_mode":"string","children":"integer","special_period":"string"}),
 "update_trip": ("更新旅行需求，每次附客户原话；未定、拒答和推测分开。家庭/朋友同行与拼团/包团分别记录。interests/concerns用topic说明兴趣或顾虑主题，其余字段topic留空。", {"field":"string","topic":"string","value":"string","state":"string","source_id":"string","quote":"string"}),
 "list_routes": ("查看本版本所有可咨询线路目录。目录是产品信息，不代表客户已选择。", {}),
 "read_route": ("按线路读取facts产品事实、itinerary逐日活动与独立住宿/交通证据、modules介绍大纲、scenarios已审核案例、materials素材或offers价格。行程景点顺序本身不是逐晚酒店表；参考内容不是必须发送的脚本。", {"route_id":"string","section":"string"}),
 "wait": ("仅定时触达评估可用：没有值得新增的内容就等待，不生成打扰客户的文字。", {"reason":"string"}),
 "search_knowledge": ("检索本版本资料，返回有来源的片段。片段足以回答即可使用，截断或需完整条件时再read_knowledge。未检索到不等于没有该服务。", {"query": "string", "destination": "string"}),
 "read_knowledge": ("读取检索到的资料及其来源、适用条件。", {"id": "string"}),
 "load_skill": ("按需读取接待方法，技能不代表产品事实。", {"name": "string"}),
 "remember_need": ("只记录客户明确表达的需求，附本会话客户消息原话。广告容量、假设问题不能当实际人数或偏好。", {"key": "string", "value": "string", "status": "string", "source_id": "string", "quote": "string"}),
 "calculate_dates": ("计算两个明确日期间的天数，不把整月当月初。", {"start": "string", "end": "string"}),
 "quote": ("按已读取的有效价格条目核对团型、年份及人数。返回报价依据，不修改价格。", {"id": "string", "date": "string", "party_size": "integer", "group_type": "string"}),
 "plan_itinerary": ("基于已读取模块组合参考行程。模块未包含交通则标为待核实；不是预订。", {"module_ids": "array", "days": "integer"}),
 "select_material": ("选用已读取的适用素材，已经展示的素材不重复。仅生成演练展示记录。", {"id": "string"}),
 "schedule_followup": ("创建演练任务；原平台英语模式不允许主动联系方式邀请。不得假称已向客户发送。", {"purpose": "string", "due_at": "string"}),
 "handoff": ("记录演练中的顾问交接与原因，不向真实顾问或客户发送消息。", {"reason": "string"}),
}
READ_ONLY = {"search_knowledge", "read_knowledge", "load_skill", "calculate_dates", "quote", "quote_route", "plan_itinerary", "plan_routes", "list_routes", "read_route", "search_route"}


def schemas(enabled):
    result=[{"type": "function", "function": {"name": name, "description": SPECS[name][0], "parameters": {
        "type": "object", "properties": {k: ({"type": v, "items": {"type": "string"}} if v == "array" else {"type": v}) for k, v in SPECS[name][1].items()},
        "required": list(SPECS[name][1]), "additionalProperties": False}}} for name in enabled]
    for tool in result:
        props=tool['function']['parameters']['properties']
        if tool['function']['name']=='remember_need':props['status']['enum']=['known','undecided','declined']
        if tool['function']['name']=='read_route':props['section']['enum']=['facts','itinerary','modules','scenarios','materials','offers','overview']
        if tool['function']['name']=='quote_route':
            props['special_period']['enum']=['unknown','ordinary','holiday']
            props['service_mode']['enum']=['shared','private','custom']
        if tool['function']['name']=='update_trip':
            props['field']['enum']=['current_priority','destination','dates','duration','party_size','composition','travel_party','service_mode','budget','accessibility','selected_route','interests','concerns']
            props['state']['enum']=['known','undecided','declined','inferred']
        if tool['function']['name']=='schedule_followup':props['purpose']['enum']=['contact_invitation','alternative_introduction','value_followup']
    return result


class Tools:
    def __init__(self, db, session, snapshot):
        self.db, self.session, self.snapshot = db, session, snapshot
        self.config = snapshot["config"]
        self.knowledge = {k["id"]: k["data"] for k in snapshot["knowledge"]}
        self.seen = set(session.payload.get("seen_knowledge", []))
        self.read = set(session.payload.get("read_knowledge", []))

    def get(self, id):
        if id not in self.read or id not in self.knowledge:
            raise ValueError("请先检索并读取该条目，禁止猜测资料编号")
        return self.knowledge[id]

    def execute(self, name, args, call_id):
        if name not in self.config["tools"]:
            return {"status": "blocked", "reason": "capability_disabled"}
        if not isinstance(args, dict) or name not in SPECS or set(args) != set(SPECS[name][1]):
            return {"status": "error", "reason": "参数缺失或包含未知字段，请按工具定义修正"}
        types = {"string": str, "integer": int, "array": list}
        if any(type(args[k]) is not types[v] for k, v in SPECS[name][1].items()):
            return {"status": "error", "reason": "Incorrect argument types"}
        previous = self.db.get(Record, call_id)
        if previous:
            if previous.kind != "tool" or previous.owner != self.session.id or previous.payload["name"] != name or previous.payload["arguments"] != args:
                return {"status": "blocked", "reason": "Idempotency key conflict"}
            return previous.payload["result"]
        try:
            result = {"status": "ok", "data": self._run(name, args)}
        except (ValueError, KeyError, TypeError) as exc:
            result = {"status": "blocked", "reason": str(exc)}
        put(self.db, "tool", {"name": name, "arguments": args, "result": result}, owner=self.session.id, id=call_id)
        self.session.payload = {**self.session.payload, "seen_knowledge": sorted(self.seen), "read_knowledge": sorted(self.read)}
        self.db.flush()
        return result

    def _run(self, name, a):
        if name=='update_trip':
            from beta.domain import TripNeeds,Claim,Evidence
            trip_id=self.session.payload.get('trip_id')
            trip=self.db.scalar(select(Record).where(Record.id==trip_id,Record.kind=='trip').with_for_update()) if trip_id else None
            if not trip:raise ValueError('This legacy session has no trip document; use its existing memory interface')
            allowed={'current_priority','destination','dates','duration','party_size','composition','travel_party','service_mode','budget','accessibility','selected_route','interests','concerns'}
            if a['field'] not in allowed:raise ValueError('Unknown trip field')
            grouped=a['field'] in ('interests','concerns')
            if grouped!=bool(a['topic'].strip()) or len(a['topic'])>100:raise ValueError('Topic is required only for interests and concerns')
            if a['state'] not in ('known','undecided','declined','inferred'):raise ValueError('Invalid claim state')
            if a['field']=='selected_route' and a['state']=='known' and a['value'] not in {r['data']['id'] for r in self.snapshot.get('routes',[])}:
                raise ValueError('Selected route must reference a route ID in this release')
            source=self.db.get(Record,a['source_id'])
            if not source or source.kind!='message' or source.owner!=self.session.id or source.payload.get('role')!='user':
                raise ValueError('Use a customer event in the current conversation')
            if not a['quote'].strip() or a['quote'] not in source.payload['content']:raise ValueError('Source quote does not match')
            previous=trip.payload.get(a['field'],{})
            if grouped:previous=previous.get(a['topic'],{})
            for evidence in previous.get('evidence',[]):
                old=self.db.get(Record,evidence['source_id'])
                if old and old.kind=='message' and old.created_at>source.created_at:raise ValueError('Older evidence cannot overwrite newer customer information')
            claim=Claim(value=a['value'],state=a['state'],evidence=[Evidence(source_id=source.id,source_kind='customer_event',quote=a['quote'])],updated_event_revision=self.session.revision)
            entry=claim.model_dump(mode='json')
            new={**trip.payload,a['field']:({**trip.payload.get(a['field'],{}),a['topic']:entry} if grouped else entry)}
            TripNeeds.model_validate(new)
            put(self.db,'need_change',{'trip_id':trip.id,'field':a['field'],'topic':a['topic'],'before':previous,'after':entry},owner=self.session.id)
            trip.payload=new;trip.revision+=1
            return {'field':a['field'],'topic':a['topic'],'claim':entry}
        routes={r['data']['id']:r['data'] for r in self.snapshot.get('routes',[])}
        if name=='plan_routes':
            ids=a['route_ids']
            if not ids or len(ids)!=len(set(ids)) or any(id not in routes for id in ids):
                raise ValueError('Choose distinct routes from this release catalogue')
            if not 1<=a['days']<=365:raise ValueError('Provide a valid holiday length')
            if any(not routes[id].get('days') for id in ids):raise ValueError('Route duration not confirmed')
            known=sum(routes[id]['days'] for id in ids)
            return {'status':'constraint_conflict' if known>a['days'] else 'reference_pending_transport',
                'ordered_routes':[{k:routes[id][k] for k in ('id','name','days','destinations','source')} for id in ids],
                'known_route_days':known,'holiday_days':a['days'],'remaining_before_transport':a['days']-known,
                'conflicts':['完整线路天数超过假期，需重新选择或另行确认可裁剪模块'] if known>a['days'] else [],
                'unconfirmed':['跨城市交通、衔接日期与抵离占时','客户特定日期可售性、库存和最终价格'],
                'scope':'whole-route reference only; no itinerary edits or booking'}
        if name=='search_route':
            import re
            route=routes.get(a['route_id'])
            if not route:raise ValueError('Route is not in this release')
            query=a['query'].strip().casefold()
            if not query:raise ValueError('Provide the question to search')
            tokens=set(re.findall(r'[a-z0-9]+',query))
            chinese=''.join(re.findall(r'[\u3400-\u9fff]',query))
            tokens.update(chinese[i:i+2] for i in range(max(0,len(chinese)-1)))
            from beta.product_sources import product_facts
            facts=product_facts(route)
            facts.extend({'id':k,'topic':v['title'],'text':v['content'],'source':v['source'],'status':v['status']}
                for k,v in self.knowledge.items() if route['id'] in v.get('route_ids',[]))
            scored=[(sum(t in (f['text']+' '+f['topic']).casefold() for t in tokens),f) for f in facts]
            scored.sort(key=lambda pair:pair[0],reverse=True)
            hits=[f for score,f in scored if score>0][:6]
            return {'route_id':route['id'],'matches':hits,'source':route['source'],'match_method':'lexical',
                'no_match_means':'可继续read_route查看目录或完整资料；不能把检索无结果解释为服务不存在。'}
        if name=='quote_route':
            if a['route_id'] not in routes:raise ValueError('Route is not in this release')
            from beta.pricing import quote_offers
            from beta.db import now
            from zoneinfo import ZoneInfo
            return quote_offers([o['data'] for o in self.snapshot.get('offers',[])],a['route_id'],a['date'],a['party_size'],
                a['service_mode'],a['children'],now().astimezone(ZoneInfo(self.config['policy']['timezone'])).date(),
                trial=self.snapshot.get('trial_only',False),special_period=a['special_period'])
        if name=='list_routes':
            return [{k:r[k] for k in ('id','name','aliases','destinations','days','status')} for r in routes.values()]
        if name=='read_route':
            route=routes.get(a['route_id'])
            if not route:raise ValueError('Route is not in this fixed release')
            if a['section'] not in ('facts','itinerary','modules','scenarios','materials','offers','overview'):raise ValueError('Unknown route section')
            if a['section']=='itinerary':
                return {'route_id':route['id'],'status':route.get('itinerary_status','unknown'),
                    'days':route.get('itinerary_days',[]),'source':route['source'],
                    'meaning':'逐日活动、当晚城市、酒店与交通时长分别记录。unknown表示未确认，不能把游览城市自动当成住宿。'}
            if a['section'] in ('materials','offers'):
                key='material_ids' if a['section']=='materials' else 'offer_ids'
                data=[r['data'] for r in self.snapshot.get(a['section'],[]) if r['data']['id'] in route[key]]
                if a['section']=='materials':
                    self.session.payload={**self.session.payload,'seen_materials':sorted(set(self.session.payload.get('seen_materials',[]))|{m['id'] for m in data})}
            else:data=({k:route[k] for k in ('id','name','destinations','days','material_ids','offer_ids','unresolved')} if a['section']=='overview' else route[a['section']])
            if a['section']=='facts':
                from beta.product_sources import product_facts
                data=product_facts(route)
                data.extend({'id':k,'topic':'reviewed_experience','text':v['content'],'source':v['source'],
                    'conditions':{'route_ids':v['route_ids']},'status':v['status']}
                    for k,v in self.knowledge.items() if route['id'] in v.get('route_ids',[]))
            if a['section']=='modules':
                from beta.product_sources import module_outline
                data=module_outline(route)
            if a['section']=='scenarios':
                data=[s for s in data if s.get('status')=='approved']
            return {'route_id':route['id'],'source':route['source'],'section':a['section'],'data':data,
                'review_status':route['status'],'reference_only':a['section'] in ('modules','scenarios')}
        if name == 'wait':
            return {'wait':True,'reason':a['reason'],'rehearsal_only':True}
        if name == "load_skill":
            if a["name"] not in self.config["skills"]:
                raise ValueError("Unknown skill")
            return {"instructions": self.config["skills"][a["name"]]}
        if name == "search_knowledge":
            if a['destination'] and a['destination'] not in self.config['destinations']:
                raise ValueError('Destination outside this release scope')
            q = a["query"].casefold().strip()
            result = []
            import re
            tokens=set(re.findall(r'[a-z0-9]+',q))
            chinese=''.join(re.findall(r'[\u3400-\u9fff]',q))
            tokens.update(chinese[i:i+2] for i in range(max(0,len(chinese)-1)))
            for id, k in self.knowledge.items():
                # Product-specific learned content is retrieved through read_route,
                # never mixed into a destination-wide result shared by other trips.
                if k.get('route_ids'):continue
                if a["destination"] and k.get('destinations') and a["destination"] not in k["destinations"]:
                    continue
                text = json.dumps(k, ensure_ascii=False).casefold()
                score=(10 if q and q in text else 0)+sum(t in text for t in tokens)
                result.append({"id": id, "title": k.get("title"), "type": k.get("type"), "destinations": k.get("destinations"),
                    "retrieval_score":score,"match":"lexical" if score else "scope_only",
                    'excerpt':k.get('content','')[:600],'excerpt_complete':len(k.get('content',''))<=600,'source':k.get('source')})
            result.sort(key=lambda item:item['retrieval_score'],reverse=True)
            # Scoped catalogue fallback is explicit; no-match never implies no service.
            if any(r['retrieval_score'] for r in result):
                result=[r for r in result if r['retrieval_score']]
            self.seen.update(x["id"] for x in result[:8])
            return result[:8]
        if name == "read_knowledge":
            if a["id"] not in self.seen or a["id"] not in self.knowledge:
                raise ValueError("Search for the knowledge entry first")
            self.read.add(a["id"])
            return self.get(a["id"])
        if name == "calculate_dates":
            return {"days": (date.fromisoformat(a["end"]) - date.fromisoformat(a["start"])).days}
        if name == "remember_need":
            source = self.db.get(Record, a["source_id"])
            if not source or source.owner != self.session.id or source.kind != "message" or source.payload.get("role") != "user":
                raise ValueError("需求必须引用本会话客户消息")
            if not a["quote"].strip() or a["quote"] not in source.payload["content"]:
                raise ValueError("引用原话不匹配")
            if a["status"] not in ("known", "undecided", "declined"):
                raise ValueError("status must be known/undecided/declined")
            if len(a["key"]) > 64 or len(a["value"]) > 600:
                raise ValueError("需求过长")
            needs = dict(self.session.payload.get("needs", {}))
            needs[a["key"]] = {**a, "event_revision": self.session.revision}
            self.session.payload = {**self.session.payload, "needs": needs}
            return needs[a["key"]]
        if name == "quote":
            k = self.get(a["id"])
            p = k.get("price")
            d = date.fromisoformat(a["date"])
            if not p or p["group_type"] != a["group_type"] or not (p["min_people"] <= a["party_size"] <= p["max_people"]):
                raise ValueError("无适用的团型或人数报价，不得借用其他报价")
            if not date.fromisoformat(p["valid_from"]) <= d <= date.fromisoformat(p["valid_until"]):
                raise ValueError("报价日期不在有效区间")
            if a['date'] in p.get('excluded_dates',[]):
                raise ValueError('This date is excluded from the approved price')
            return {"price": p, "source": k["source"], "reference_only": True, 'requires_confirmation':p.get('requires_confirmation',True)}
        if name == "plan_itinerary":
            modules = [self.get(id) for id in a["module_ids"]]
            if not modules or any(k.get("type") != "itinerary_module" for k in modules):
                raise ValueError("需使用已批准的行程模块")
            if any(type(k.get('days')) is not int or k['days']<=0 for k in modules):
                raise ValueError('Itinerary module lacks confirmed duration')
            if any(not set(k.get("destinations", [])) <= set(self.config["destinations"]) for k in modules):
                raise ValueError("超出允许规划的目的地")
            days = sum(k.get("days", 0) for k in modules)
            if days > a["days"]:
                raise ValueError("已知游览天数已超出客户假期")
            return {"modules": modules, "known_days": days, "remaining_days": a["days"] - days,
                    "status": "reference_pending_transport", "unconfirmed": ["跨城交通及抵离占时尚需核实", "资源与最终费用尚未确认"]}
        if name == "select_material":
            material=next((m for m in self.snapshot.get('materials',[]) if m['data']['id']==a['id']),None)
            if material:
                data=material['data']
                if a['id'] not in self.session.payload.get('seen_materials',[]):raise ValueError('Read route materials first')
                if not data['available']:raise ValueError('Material file migration/verification not complete')
                shown=list(self.session.payload.get('material_hashes',[]))
                if data['sha256'] in shown:return {'skipped':'already_presented'}
                self.session.payload={**self.session.payload,'material_hashes':[*shown,data['sha256']]}
                return {'rehearsal_only':True,'material':data,
                    'url':'/__reception_beta/api/releases/'+self.session.payload['release_id']+'/materials/'+material['id']+'/content'}
            k = self.get(a["id"])
            if k.get("type") != "material":
                raise ValueError("条目不是素材")
            sent = list(self.session.payload.get("materials", []))
            if a["id"] in sent:
                return {"skipped": "already_presented"}
            sent.append(a["id"])
            self.session.payload = {**self.session.payload, "materials": sent}
            return {"rehearsal_only": True, "material": k}
        if name == "schedule_followup":
            mode = self.config["modes"][self.session.payload["mode"]]
            if a["purpose"] not in ("contact_invitation", "alternative_introduction", "value_followup"):
                raise ValueError("Unknown followup purpose")
            if a["purpose"] == "contact_invitation" and not mode["proactive_contact"]:
                raise ValueError("当前模式禁止主动索取联系方式")
            when = datetime.fromisoformat(a["due_at"])
            if when.tzinfo is None:
                raise ValueError("到期时间必须带时区")
            from beta.db import now
            if when <= now() or not self.config["policy"]["daily_followups"]:
                raise ValueError("Followup time must be in the future and policy enabled")
            existing = self.session.payload.get("followup")
            if existing and existing.get("status") == "pending":
                raise ValueError("已有待评估任务，不重复创建")
            task = {**a, "status": "pending", "source_revision": self.session.revision, "rehearsal_only": True}
            self.session.payload = {**self.session.payload, "followup": task}
            self.db.add(Job(kind="followup", owner=self.session.id, status="scheduled", available_at=when,
                dedup_key="followup:" + self.session.id + ":" + str(self.session.revision),
                payload={"revision": self.session.revision, "purpose": a["purpose"]}))
            return task
        if name == "handoff":
            self.session.payload = {**self.session.payload, "handoff": a["reason"], "followup": None}
            return {"rehearsal_only": True, "reason": a["reason"]}
        raise ValueError("Unsupported tool")
