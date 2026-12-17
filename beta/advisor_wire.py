"""Short, auditable catalogue evidence for a *single* advisor turn.

This module never edits the catalogue, the session, user input, the model's
answer or the tool execution log. It operates on already authorized model
views. File names and checksums are not service facts or guest preferences.
"""
from collections import Counter
from hashlib import sha256
import json


def source_key(source):
    encoded=json.dumps(source,ensure_ascii=False,sort_keys=True,separators=(',',':'))
    return sha256(encoded.encode('utf8')).hexdigest()[:24]


def _source(row):
    keys={'pointer','source_id','sha256'}
    # Recognize an exact source record only. Unknown fields may contain
    # qualifications, so keep any extended format intact.
    if (isinstance(row,dict) and keys <= row.keys() <= keys | {'schema_version','source_kind'}
            and all(isinstance(row[k],str) for k in keys)
            and len(row['sha256'])==64 and all(c in '0123456789abcdefABCDEF' for c in row['sha256'])):
        ref={'audit_ref':source_key(row)}
        if 'source_kind' in row:
            ref['source_kind']=row['source_kind']
        return ref
    return row


def source_view(data):
    """Keep exact fact values, scope, terms and keys, index administrative provenance."""
    if isinstance(data,list):
        return [source_view(item) for item in data]
    if not isinstance(data,dict):
        return data
    return {key:([_source(v) for v in item] if key=='evidence' and isinstance(item,list)
                 else source_view(item)) for key,item in data.items()}


def _knowledge_index(result):
    # Search returns article metadata, never the answer. A shared region
    # name in a body can rank an off-topic record. Expose literal title
    # overlap separately and retain every candidate, including translations.
    matches=result.get('matches',[])
    articles=[m for m in matches if (m.get('entity') or {}).get('kind')=='knowledge']
    if len(articles)<2:
        return
    for m in articles:
        entity=m['entity']
        names=' '.join(entity.get('names',{}).values()).casefold()
        m['literal_title_terms']=[w for w in m.get('matched_query_words',[]) if w.casefold() in names]
        if (entity.get('duration_days') or {}).get('state')=='unknown':
            if set(entity['duration_days']) <= {'state','value','schema_version','evidence','updated_event_revision','supersedes'} and not entity['duration_days'].get('evidence'):
                entity['duration_days']={'state':'unknown'}
        if m.get('planning_conditions') is not None:
            m['planning_conditions']={k:v for k,v in m['planning_conditions'].items() if v}
    result['article_index_scope']=(
        'Titles and literal overlap are orientation only. A region name alone is weak evidence. '
        'Read relevant article IDs together to verify answers. No article here verifies a live schedule.')


class TurnEvidence:
    """Share the actual search footprint, never a guess at user intent."""

    def __init__(self):
        self.finished=Counter()
        self.opened=set()
        self.unpriced=set()
        self.shown=set()

    def project(self, name, result, arguments):
        view=source_view(result)
        if result.get('status')=='success':
            self.finished[name]+=1
            if name=='search_catalog':
                _knowledge_index(view)
            if name=='read_catalog':
                self.opened.update(i['id'] for i in result.get('items',[]) if i.get('id'))
            if name=='present' and (result.get('kind')=='quote' or (
                    result.get('kind')=='introduction' and result.get('complete'))):
                self.shown.add(result['kind'])
        if (name=='quote' and result.get('quote_record_id')
                and isinstance(arguments,dict) and isinstance(arguments.get('product_id'),str)):
            pid=arguments['product_id']
            if result.get('quote_kind')=='unpriced':
                self.unpriced.add(pid)
            else:
                self.unpriced.discard(pid)
        return view

    def progress(self):
        if not (self.opened or self.unpriced or self.shown or self.finished['search_catalog']):
            return {}
        return {'lookups':self.finished['search_catalog'],'details_read':sorted(self.opened),
                'no_price_in_last_quote':sorted(self.unpriced),'presentations_recorded':sorted(self.shown),
                'use':('Answer the guest’s actual question with these results when sufficient. '
                       'If another lookup adds nothing, explain the outstanding point and finish. '
                       'A displayed card only needs the part it did not cover. '
                       'Audit references locate file records only. They do not verify new claims.')}


def earlier_directories(messages):
    """After a later successful detail read, keep prior searches as indexes.

    The page reached the model in full first. Keep the original arguments,
    names, IDs, matched terms, affinities and constraints in rank order.
    Never rewrite a read, a quote or a tool failure. The model can reopen
    an earlier hit but cannot use this navigation index as service evidence.
    """
    calls={c['id']:c['function']['name'] for m in messages if m.get('role')=='assistant'
           for c in (m.get('tool_calls') or []) if c.get('id') and c.get('function',{}).get('name')}
    later_read=False
    batch_read=False
    out=list(messages)
    for i in range(len(messages)-1,-1,-1):
        message=messages[i]
        if message.get('role')=='assistant':
            later_read=later_read or batch_read
            continue
        if message.get('role')!='tool':
            continue
        name=calls.get(message.get('tool_call_id'))
        if name not in ('search_catalog','read_catalog'):
            continue
        try:
            view=json.loads(message['content'])
        except (KeyError,ValueError,TypeError):
            continue
        if not isinstance(view,dict) or view.get('status')!='success':
            continue
        if name=='read_catalog':
            if view.get('items'):
                batch_read=True
            continue
        if not later_read or len(message['content'])<3500:
            continue
        keys=('position','matched_query_words','unknown_constraints','ambiguous_constraints',
              'destination_ids','preference_matches','lexical_score','local_days','literal_title_terms')
        hits=[]
        routes=view.get('route_index',{}).get('entries',[])
        occupied={r.get('position') for r in routes}
        slots=(p for p in range(1,len(routes)+len(view.get('matches',[]))+1) if p not in occupied)
        for pos,match in zip(slots,view.get('matches',[])):
            entity=match.get('entity') or {}
            hit={k:entity[k] for k in ('id','kind','names') if k in entity}
            hit.update({k:match[k] for k in keys if match.get(k) or match.get(k)==0})
            hit.setdefault('position',pos)
            hits.append(hit)
        for route in routes:
            hits.append({k:route[k] for k in ('id','names',*keys) if k in route})
        if not hits or not all(t.get('id') and type(t.get('position')) is int for t in hits):
            continue
        coverage=view.get('coverage',{})
        index={k:view[k] for k in ('status','source_as_of','duration_comparison','topic_evidence',
                                    'local_duration_directory','query_scope') if k in view}
        index.update({'prior_directory_only':sorted(hits,key=lambda t:t.get('position',0)),
                      'coverage':coverage,
                      'reload':'Earlier discovery, not service evidence. Read the relevant IDs for scope, terms and facts.'})
        short=json.dumps(index,ensure_ascii=False,separators=(',',':'))
        if len(short)<len(message['content']):
            out[i]={**message,'content':short}
    return out
