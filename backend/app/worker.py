"""Durable one-CV-at-a-time worker. Can also be launched separately."""
import json
import logging
import math
import random
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, date
from decimal import Decimal, InvalidOperation
from .config import settings as s
from .db import engine, one, rows, run, insert, dump, load
from .documents import extract_text, local_contacts, redact_contacts, contact_source, DocumentError
from .positions import detail
from . import ai
from .matching import evidence_counts, choose_position

logger=logging.getLogger("cv.worker")

def refresh_batch(c,bid):
    t=one(c,"""SELECT COUNT(*) AS n,SUM(job_status='completed') AS done,
        SUM(job_status='failed') AS failed,SUM(job_status='cancelled') AS cancelled
        FROM cv_jobs WHERE batch_id=:b""",b=bid)
    n=t["n"]; done=int(t["done"] or 0); failed=int(t["failed"] or 0); cancelled=int(t["cancelled"] or 0)
    if n and done+failed+cancelled==n:
        status="completed_with_errors" if failed or cancelled else "completed"
        run(c,"UPDATE batches SET batch_status=:s,finished_at=UTC_TIMESTAMP(6) WHERE id=:b AND batch_status NOT IN ('cancelled','paused')",s=status,b=bid)
    else:
        run(c,"UPDATE batches SET batch_status='processing',started_at=COALESCE(started_at,UTC_TIMESTAMP(6)),finished_at=NULL WHERE id=:b AND batch_status='queued'",b=bid)

def claim():
    t=ai.now()
    with engine.begin() as c:
        expired=rows(c,"SELECT id,batch_id,attempt_count,max_attempts FROM cv_jobs WHERE job_status='processing' AND lease_expires_at<=:t LIMIT 50 FOR UPDATE SKIP LOCKED",t=t)
        for j in expired:
            state="failed" if j["attempt_count"]>=j["max_attempts"] else "retry_wait"
            run(c,"""UPDATE cv_jobs SET job_status=:s,lease_token=NULL,lease_worker_id=NULL,lease_expires_at=NULL,
                 next_attempt_at=:t,last_error_code='LEASE_EXPIRED',last_error_summary='Worker interrupted; recovering.',
                 finished_at=CASE WHEN :s='failed' THEN :t ELSE NULL END WHERE id=:id""",s=state,t=t,id=j["id"])
            refresh_batch(c,j["batch_id"])
        j=one(c,"""SELECT j.* FROM cv_jobs j JOIN batches b ON b.id=j.batch_id
           WHERE j.job_status IN ('queued','retry_wait','quota_wait') AND j.next_attempt_at<=:t
           AND j.attempt_count<j.max_attempts AND b.batch_status IN ('queued','processing')
           ORDER BY j.priority DESC,j.next_attempt_at,j.id LIMIT 1 FOR UPDATE SKIP LOCKED""",t=t)
        if not j:return None
        lease=str(uuid.uuid4())
        run(c,"""UPDATE cv_jobs SET job_status='processing',lease_token=:lease,lease_worker_id='cv-worker',
           lease_expires_at=:exp,started_at=COALESCE(started_at,:t),finished_at=NULL WHERE id=:id""",
           lease=lease,exp=t+timedelta(seconds=max(300,s.timeout+180)),t=t,id=j["id"])
        j["lease_token"]=lease
        refresh_batch(c,j["batch_id"])
        return j

def heartbeat(job,stage):
    with engine.begin() as c:
        result=run(c,"""UPDATE cv_jobs SET stage=:stage,lease_expires_at=:e
             WHERE id=:id AND lease_token=:l AND job_status='processing'""",
             stage=stage,e=ai.now()+timedelta(seconds=max(300,s.timeout+180)),id=job["id"],l=job["lease_token"])
        if result.rowcount!=1: raise ai.RetryJob("STALE","Job lease expired.",permanent=True)

def norm(text):
    return " ".join(str(text).casefold().split())

def supported_quote(quote,text):
    return isinstance(quote,str) and bool(norm(quote)) and len(quote)<=1000 and norm(quote) in norm(text)

def cast_value(value, kind):
    if value is None:return None
    if kind in ("text","long_text","email","phone","url"):
        if not isinstance(value,str): raise ValueError("Expected text")
        if len(value)>10000: raise ValueError("Value too long")
        if kind=="email" and not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+",value): raise ValueError("Invalid email")
        return value
    if kind=="integer":
        if isinstance(value,bool) or not re.fullmatch(r"-?\d+",str(value)): raise ValueError("Expected integer")
        return int(value)
    if kind=="decimal":
        v=Decimal(str(value))
        if not v.is_finite(): raise ValueError("Invalid decimal")
        out=float(v)
        if not math.isfinite(out):raise ValueError("Invalid decimal")
        return out
    if kind=="date":
        return date.fromisoformat(str(value)).isoformat()
    if kind=="boolean":
        if value is True or str(value).lower()=="true":return True
        if value is False or str(value).lower()=="false":return False
        raise ValueError("Expected true or false")
    if kind in ("list","json"):
        v=json.loads(value) if isinstance(value,str) else value
        if kind=="list" and not isinstance(v,list): raise ValueError("Expected JSON array")
        json.dumps(v,allow_nan=False)
        return v
    raise ValueError("Unsupported field type")

def clean_analysis(result, specs, text, contacts):
    """Enforce supplied position IDs; validate and fill absent fields safely."""
    if not isinstance(result,dict) or not isinstance(result.get("positions"),list): raise ValueError("Bad response")
    received={}
    for p in result["positions"]:
        if not isinstance(p,dict) or type(p.get("position_version_id")) is not int: raise ValueError("Invalid position")
        vid=p["position_version_id"]
        if vid in received: raise ValueError("Duplicate position")
        received[vid]=p
    if set(received)!={p["version_id"] for p in specs}: raise ValueError("Incomplete position response")
    cleaned=[]
    for spec in specs:
        result_p=received[spec["version_id"]]
        def indexed(items,key,allowed):
            if not isinstance(items,list): raise ValueError("Invalid response list")
            out={}
            for item in items:
                if not isinstance(item,dict) or type(item.get(key)) is not int or item[key] not in allowed or item[key] in out:
                    raise ValueError("Unknown or duplicate field/criterion")
                out[item[key]]=item
            return out
        permitted={f["id"] for f in spec["fields"] if not f["is_contact_or_private"] and not contact_source(f)}
        fields=indexed(result_p.get("fields"),"field_id",permitted)
        criteria=indexed(result_p.get("criteria"),"criterion_id",{k["id"] for k in spec["criteria"]})
        if set(fields)!=permitted or set(criteria)!={k["id"] for k in spec["criteria"]}:
            raise ValueError("Incomplete field or criterion response")
        out_fields=[]; out_criteria=[]
        for f in spec["fields"]:
            if contact_source(f):
                val=contacts.get(contact_source(f))
                status="documented" if val else "not_mentioned"
                quote="Local contact extraction; verify original CV." if val else ""
            elif f["is_contact_or_private"]:
                val=None; status="not_assessed"; quote=""
            else:
                v=fields.get(f["id"],{}); val=v.get("value"); quote=v.get("quote","")
                if val is None: status="not_mentioned"; quote=""
                elif not supported_quote(quote,text): val=None;status="unclear";quote=""
                else: status="documented"
            try: val=cast_value(val,f["data_type"])
            except (ValueError,TypeError,InvalidOperation,OverflowError): val=None; status="invalid"
            out_fields.append({"id":f["id"],"value":val,"status":status,"quote":quote})
        for k in spec["criteria"]:
            v=criteria.get(k["id"],{}); status=v.get("status","not_mentioned"); quote=v.get("quote","")
            if status not in {"documented","partially_documented","not_mentioned","unclear","conflicting"}: status="unclear"
            if status in {"documented","partially_documented","conflicting"} and not supported_quote(quote,text): status="unclear";quote=""
            if not supported_quote(quote,text):quote=""
            out_criteria.append({"id":k["id"],"status":status,"quote":quote,"is_essential":bool(k.get("is_essential"))})
        states=[k["status"] for k in out_criteria]
        suggestion="unclear" if not states or any(x!="not_mentioned" for x in states) else "no_documented_match"
        cleaned.append({"version":spec["version_id"],"fields":out_fields,"criteria":out_criteria,"suggestion":suggestion})
    winner, reason = choose_position([{"mapping_id":a["version"], **evidence_counts(a["criteria"])} for a in cleaned])
    for a in cleaned:
        if a["version"] == winner:
            a["suggestion"] = "suggested"
        a["summary"] = reason if winner is None or a["version"] == winner else "Another position has stronger documented evidence."
    return cleaned

def prompt_specs(specs):
    return [{"position_version_id":p["version_id"],"position_name":p["position_name"],"description":p["job_description"],
       "fields":[{"field_id":f["id"],"field_label":f["field_label"],"data_type":f["data_type"],"instruction":f["extraction_instruction"]}
                 for f in p["fields"] if not f["is_contact_or_private"] and not contact_source(f)],
       "criteria":[{"criterion_id":k["id"],"requirement":k["requirement_text"],"is_essential":bool(k["is_essential"])} for k in p["criteria"]]} for p in specs]

def request_groups(text, specs, section, limit):
    """Partition the complete catalog by response size and configured input budget.

    Each chunk includes a full CV, never silently truncates criteria or fields.
    Split exceptionally large individual position definitions as necessary.
    """
    def fits(group):
        return ai.estimate_request(text,prompt_specs(group))<=s.tpm
    pending=[]; size=0
    for spec in specs:
        items=spec[section]
        if not items:continue
        offset=0
        while offset<len(items):
            n=min(limit,len(items)-offset)
            part={**spec,section:items[offset:offset+n]}
            while n>1 and not fits([part]):
                n=max(1,n//2);part={**spec,section:items[offset:offset+n]}
            if not fits([part]):
                raise ai.RetryJob("INPUT_TOO_LARGE","CV and a single requirement exceed the configured request budget.",permanent=True)
            if pending and (size+n>limit or len(pending)>=8 or
                    any(p["version_id"]==part["version_id"] for p in pending) or not fits(pending+[part])):
                yield pending
                pending=[];size=0
            pending.append(part);size+=n;offset+=n
    if pending:yield pending

def active_lease(c,job):
    if not one(c,"SELECT id FROM cv_jobs WHERE id=:j AND lease_token=:l AND job_status='processing' FOR UPDATE",j=job["id"],l=job["lease_token"]):
        raise ai.RetryJob("STALE","Job lease expired.",permanent=True)

def checkpoint(c,job):
    # Attempt counter is per unfinished chunk. ai_api_attempts retains total requests.
    run(c,"UPDATE cv_jobs SET attempt_count=0 WHERE id=:j AND lease_token=:l",j=job["id"],l=job["lease_token"])

def checked_call(job,text,specs,contacts):
    heartbeat(job,"ai_analysis")
    result=ai.call(job,text,prompt_specs(specs))
    try:return clean_analysis(result,specs,text,contacts)
    except (TypeError,ValueError,KeyError):raise ai.RetryJob("SCHEMA_MISMATCH","Incomplete or invalid AI response. Retrying.",5)

def process(job):
    heartbeat(job,"text_extraction")
    with engine.connect() as c:
        doc=one(c,"SELECT * FROM cv_documents WHERE id=:d",d=job["document_id"])
        versions=rows(c,"SELECT position_version_id FROM batch_positions WHERE batch_id=:b ORDER BY position_version_id",b=job["batch_id"])
        specs=[detail(c,v["position_version_id"]) for v in versions]
        cached=one(c,"SELECT extracted_text FROM cv_extractions WHERE document_id=:d AND extraction_version_key='local-parser-v1'",d=job["document_id"])
    if not doc or not specs:raise DocumentError("Missing document or position.")
    if doc["data_classification"]=="real_candidate" and not s.real_allowed:
        raise DocumentError("Real CVs require approved paid AI processing.")
    raw,pg=(cached["extracted_text"],doc["page_count"]) if cached and cached["extracted_text"] else extract_text(doc)
    contacts=local_contacts(raw)
    redacted=redact_contacts(raw,contacts)
    heartbeat(job,"persist")
    with engine.begin() as c:
        active_lease(c,job)
        doc=one(c,"SELECT * FROM cv_documents WHERE id=:d FOR UPDATE",d=doc["id"])
        candidate=doc["candidate_id"]
        if not candidate:
            candidate=insert(c,"INSERT INTO candidates(candidate_ref) VALUES(:ref)",ref=str(uuid.uuid4()))
            run(c,"INSERT INTO candidate_contacts(candidate_id,full_name,email,phone) VALUES(:c,:n,:e,:p)",c=candidate,n=contacts["full_name"],e=contacts["email"],p=contacts["phone"])
        run(c,"UPDATE cv_documents SET candidate_id=:c,page_count=:pg,document_status='validated' WHERE id=:d",c=candidate,pg=pg,d=doc["id"])
        current=one(c,"SELECT id FROM cv_extractions WHERE document_id=:d AND extraction_version_key='local-parser-v1'",d=doc["id"])
        ex=current["id"] if current else insert(c,"""INSERT INTO cv_extractions(document_id,extraction_version_key,parser_version,prompt_version,extracted_text)
                VALUES(:d,'local-parser-v1','local-parser-v1','local',:raw)""",d=doc["id"],raw=raw)
        existing=rows(c,"SELECT id,position_version_id FROM candidate_mappings WHERE batch_id=:b AND document_id=:d",b=job["batch_id"],d=doc["id"])
        mapping={m["position_version_id"]:m["id"] for m in existing}
        for spec in specs:
            v=spec["version_id"]
            if v not in mapping:
                mapping[v]=insert(c,"""INSERT INTO candidate_mappings(batch_id,document_id,position_version_id,extraction_id,ai_suggestion,model_name,prompt_version)
                     VALUES(:b,:d,:v,:e,'not_assessed',:model,'criteria-v3-auto-catalog')""",b=job["batch_id"],d=doc["id"],v=v,e=ex,model=s.model)
        stored=rows(c,"""SELECT e.* FROM mapping_criterion_evidence e JOIN candidate_mappings m ON m.id=e.mapping_id
           WHERE m.batch_id=:b AND m.document_id=:d""",b=job["batch_id"],d=doc["id"])
    done={(k["position_version_id"],k["criterion_id"]):k["ai_evidence_status"] for k in stored}
    missing=[{**p,"fields":[],"criteria":[k for k in p["criteria"] if (p["version_id"],k["id"]) not in done]} for p in specs]
    # After an invalid/truncated response, retry a smaller unfinished request group.
    shrink=2**min(4,job["attempt_count"]) if job.get("last_error_code") in {"SCHEMA_MISMATCH","INVALID_RESPONSE"} else 1
    # Stage 1: assess requirements across the ENTIRE frozen active catalog.
    for group in request_groups(redacted,missing,"criteria",max(1,24//shrink)):
        assessed=checked_call(job,redacted,group,contacts)
        with engine.begin() as c:
            active_lease(c,job)
            for a in assessed:
                for k in a["criteria"]:
                    run(c,"""INSERT INTO mapping_criterion_evidence(mapping_id,position_version_id,criterion_id,ai_evidence_status,evidence_json)
                        VALUES(:m,:v,:k,:status,:e)""",m=mapping[a["version"]],v=a["version"],k=k["id"],status=k["status"],e=dump({"quote":k["quote"]}) if k["quote"] else None)
                    done[(a["version"],k["id"])]=k["status"]
            checkpoint(c,job)
    assessments=[{"mapping_id":p["version_id"],**evidence_counts([
        {**k,"status":done[(p["version_id"],k["id"])]} for k in p["criteria"]])} for p in specs]
    winner,reason=choose_position(assessments)
    # Stage 2: extract the actual winner's dynamic columns, not the whole catalog.
    if winner is not None:
        spec=next(p for p in specs if p["version_id"]==winner)
        with engine.connect() as c:
            populated={r["field_id"] for r in rows(c,"SELECT field_id FROM mapping_values WHERE mapping_id=:m",m=mapping[winner])}
        missing_fields=[f for f in spec["fields"] if f["id"] not in populated]
        for group in request_groups(redacted,[{**spec,"criteria":[],"fields":missing_fields}],"fields",max(1,10//shrink)):
            # A group with only local/private fields needs no external request.
            if not any(p["fields"] for p in prompt_specs(group)):
                response={"positions":[{"position_version_id":p["version_id"],"fields":[],"criteria":[]} for p in group]}
                extracted=clean_analysis(response,group,redacted,contacts)
            else:extracted=checked_call(job,redacted,group,contacts)
            with engine.begin() as c:
                active_lease(c,job)
                for a in extracted:
                    for f in a["fields"]:
                        run(c,"""INSERT INTO mapping_values(mapping_id,position_version_id,field_id,ai_value,extraction_status,evidence_json)
                            VALUES(:m,:v,:f,:value,:status,:e)""",m=mapping[a["version"]],v=a["version"],f=f["id"],value=dump(f["value"]),status=f["status"],e=dump({"quote":f["quote"]}) if f["quote"] else None)
                checkpoint(c,job)
    heartbeat(job,"persist")
    with engine.begin() as c:
        active_lease(c,job)
        for a in assessments:
            v=a["mapping_id"]
            suggestion="suggested" if v==winner else "unclear" if a["evidence_count"] else "no_documented_match"
            run(c,"UPDATE candidate_mappings SET ai_suggestion=:s,ai_summary=:r WHERE id=:m",
                s=suggestion,r=reason if winner is None or v==winner else "Another position has stronger documented evidence.",m=mapping[v])
        run(c,"""UPDATE cv_jobs SET job_status='completed',stage='done',lease_token=NULL,lease_worker_id=NULL,lease_expires_at=NULL,
             last_error_code=NULL,last_error_summary=NULL,finished_at=UTC_TIMESTAMP(6) WHERE id=:j""",j=job["id"])
        refresh_batch(c,job["batch_id"])

def fail(job, error):
    t=ai.now()
    with engine.begin() as c:
        j=one(c,"SELECT * FROM cv_jobs WHERE id=:id AND lease_token=:l AND job_status='processing' FOR UPDATE",id=job["id"],l=job["lease_token"])
        if not j:return
        attempts=j["attempt_count"]
        if error.code=="QUOTA": # A provider rate-limit response is a pause, not an exhausted retry.
            attempts=max(0,attempts-1)
        terminal=error.permanent or attempts>=j["max_attempts"]
        state="failed" if terminal else "quota_wait" if error.quota else "retry_wait"
        delay=error.delay if error.quota else max(error.delay,min(300,5*2**min(j["attempt_count"],6))+random.uniform(0,2))
        run(c,"""UPDATE cv_jobs SET job_status=:s,attempt_count=:attempts,lease_token=NULL,lease_worker_id=NULL,lease_expires_at=NULL,
             next_attempt_at=:next,last_error_code=:code,last_error_summary=:summary,
             finished_at=:finished WHERE id=:id""",s=state,attempts=attempts,next=t+timedelta(seconds=delay),
             code=error.code,summary=error.message,finished=t if terminal else None,id=j["id"])
        run(c,"INSERT INTO cv_job_events(job_id,event_type,event_summary) VALUES(:j,:s,:m)",j=j["id"],s=state,m=error.message)
        refresh_batch(c,j["batch_id"])

def worker_loop(stop):
    configured=False
    while not stop.is_set():
        job=None
        try:
            if not configured: ai.sync_config();configured=True
            job=claim()
            if job:
                try:process(job)
                except DocumentError as e:fail(job,ai.RetryJob("DOCUMENT",str(e),permanent=True))
                except ai.RetryJob as e:fail(job,e)
                except Exception:
                    logger.error("Unexpected CV pipeline error; job will be marked for manual retry.")
                    fail(job,ai.RetryJob("PROCESSING_ERROR","Processing interrupted. Review configuration and retry.",permanent=True))
            else:stop.wait(s.poll)
        except Exception:
            logger.error("Worker/database temporarily unavailable; will reconnect.")
            stop.wait(5)

if __name__=="__main__":
    logging.basicConfig(level=logging.INFO)
    stop=threading.Event()
    try:worker_loop(stop)
    except KeyboardInterrupt:stop.set()
