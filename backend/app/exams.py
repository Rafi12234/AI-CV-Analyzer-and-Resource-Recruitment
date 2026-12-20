"""Position-linked recruitment examinations; applicant sessions are separate from owner auth."""
import base64
import hashlib
import hmac
import io
import json
import re
import secrets
import smtplib
import ssl
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from email.message import EmailMessage
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, model_validator
from .auth import owner
from .batches import batch_assignments, xcell
from .config import settings as s
from .db import engine, one, rows, run, insert, dump, load

router=APIRouter(prefix="/api/exams", tags=["examinations"])
public=APIRouter(prefix="/api/exam-access",tags=["candidate examination"])
EMAIL=re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
TOKEN=re.compile(r"^[a-f0-9]{64}$")
SESSION="exam_session"
QUESTION_TYPES=Literal["yes_no","single","multiple","dropdown","short","descriptive","scale","number","date","time","single_grid","multiple_grid"]
CHOICE={"yes_no","single","multiple","dropdown","scale"}
GRIDS={"single_grid","multiple_grid"}
EVENT_TYPES=Literal["tab_hidden","fullscreen_exit","camera_interrupted","microphone_interrupted","navigation_attempt","face_absent","multiple_faces","gaze_away","tracking_unavailable","network_gap"]
TECHNICAL={"tab_hidden","fullscreen_exit","camera_interrupted","microphone_interrupted","navigation_attempt"}
TERMINAL={"submitted","timed_out","review_required","withdrawn"}

def now():
    return datetime.now(timezone.utc).replace(tzinfo=None)

def iso(value):
    return value.replace(tzinfo=timezone.utc).isoformat() if value else None

def utc(value):
    if value.tzinfo is None:raise ValueError("Use a timezone-aware examination schedule.")
    return value.astimezone(timezone.utc).replace(tzinfo=None)

def digest(value):
    if len(s.secret)<32:raise HTTPException(503,"Backend security configuration is missing.")
    return hmac.new(s.secret.encode(),str(value).encode(),hashlib.sha256).hexdigest()

def normalize_email(value):
    value=value.strip().lower()
    if len(value)>254 or not EMAIL.fullmatch(value):
        raise ValueError("Enter a valid email address.")
    return value

def nonempty(value):
    return value not in (None,"",[],{})

def valid_image(value):
    if value is None:return None
    if len(value)>700000:raise ValueError("Image exceeds 512 KB.")
    m=re.fullmatch(r"data:image/(png|jpeg);base64,([A-Za-z0-9+/=]+)",value)
    if not m:raise ValueError("Use a PNG or JPEG image.")
    try:raw=base64.b64decode(m[2],validate=True)
    except ValueError:raise ValueError("Invalid image.") from None
    if len(raw)>512*1024 or not (raw.startswith(b"\x89PNG\r\n\x1a\n") if m[1]=="png" else raw.startswith(b"\xff\xd8\xff")):
        raise ValueError("Invalid or oversized image.")
    return value

def normalize_answer(kind,value,options,grid_rows):
    if value is None or value=="":return None
    if kind in CHOICE:
        if kind=="multiple":
            if not isinstance(value,list) or not all(isinstance(x,str) and x in options for x in value) or len(value)!=len(set(value)):
                raise ValueError("Invalid selected options.")
            return sorted(value) or None
        if not isinstance(value,str) or value not in options:raise ValueError("Invalid selected option.")
        return value
    if kind in GRIDS:
        if not isinstance(value,dict) or any(k not in grid_rows for k in value):raise ValueError("Invalid grid answer.")
        out={}
        for k,v in value.items():
            entry=normalize_answer("single" if kind=="single_grid" else "multiple",v,options,[])
            if nonempty(entry):out[k]=entry
        return out or None
    if not isinstance(value,str) or len(value)>10000:raise ValueError("Invalid text response.")
    value=value.strip()
    if not value:return None
    if kind=="number":
        try:
            v=Decimal(value)
            if not v.is_finite() or len(value)>60 or abs(v)>Decimal("1e100"):raise ValueError("Invalid number.")
            return str(v.normalize())
        except InvalidOperation:raise ValueError("Invalid number.") from None
    if kind=="date":
        try:return datetime.strptime(value,"%Y-%m-%d").date().isoformat()
        except ValueError:raise ValueError("Invalid date.") from None
    if kind=="time" and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",value):raise ValueError("Invalid time.")
    return value

class Question(BaseModel):
    question_type:QUESTION_TYPES = "single"
    question_text:str=Field(min_length=1,max_length=5000)
    image_data:str|None=Field(default=None,max_length=700000)
    options:list[str]=Field(default_factory=list,max_length=30)
    grid_rows:list[str]=Field(default_factory=list,max_length=20)
    correct_answer:Any=None
    marks:Decimal=Field(default=Decimal("1"),ge=0,le=1000,max_digits=6,decimal_places=2)
    is_required:bool=True

    @model_validator(mode="after")
    def validate_question(self):
        self.question_text=self.question_text.strip()
        if not self.question_text:raise ValueError("Question text is required.")
        self.options=[x.strip() for x in self.options]
        self.grid_rows=[x.strip() for x in self.grid_rows]
        if self.question_type=="yes_no":self.options=["Yes","No"]
        if self.question_type in CHOICE|GRIDS:
            if len(self.options)<2 or len(set(self.options))!=len(self.options) or any(not x or len(x)>300 for x in self.options):
                raise ValueError("Choice questions need at least two distinct options.")
        else:self.options=[]
        if self.question_type in GRIDS:
            if not self.grid_rows or len(set(self.grid_rows))!=len(self.grid_rows) or any(not x or len(x)>300 for x in self.grid_rows):
                raise ValueError("Grid questions need distinct rows.")
        else:self.grid_rows=[]
        self.correct_answer=normalize_answer(self.question_type,self.correct_answer,self.options,self.grid_rows)
        if self.question_type=="descriptive":self.correct_answer=None
        if self.correct_answer is not None and self.question_type in GRIDS and set(self.correct_answer)!=set(self.grid_rows):
            raise ValueError("The grid answer key must cover every row.")
        self.image_data=valid_image(self.image_data)
        return self

class ExamSpec(BaseModel):
    position_id:int=Field(gt=0)
    title:str=Field(min_length=1,max_length=200)
    instructions:str=Field(default="",max_length=10000)
    duration_minutes:int=Field(ge=1,le=480)
    opens_at:datetime
    closes_at:datetime
    require_proctoring:bool=True
    questions:list[Question]=Field(min_length=1,max_length=100)

    @model_validator(mode="after")
    def validate_exam(self):
        self.title=self.title.strip()
        if not self.title:raise ValueError("Enter an exam title.")
        opens,closes=utc(self.opens_at),utc(self.closes_at)
        if closes<=opens or (closes-opens).total_seconds()<self.duration_minutes*60:
            raise ValueError("The examination window must cover the full duration.")
        if sum(len(q.image_data or "") for q in self.questions)>8_000_000:
            raise ValueError("Total question images exceed the examination limit.")
        return self

class EmailInput(BaseModel):
    email:str=Field(min_length=3,max_length=254)

class OTPInput(EmailInput):
    code:str=Field(pattern=r"^\d{6}$")

class StartInput(BaseModel):
    consent:bool
    camera_ready:bool=False
    microphone_ready:bool=False
    fullscreen_ready:bool=False
    tracking_ready:bool=False

class AnswerInput(BaseModel):
    answers:dict[int,Any]=Field(default_factory=dict,max_length=100)

class EventInput(BaseModel):
    event_ref:uuid.UUID
    event_type:EVENT_TYPES
    duration_ms:int|None=Field(default=None,ge=0,le=300000)

class GradeInput(BaseModel):
    marks:dict[int,Decimal]=Field(default_factory=dict,max_length=100)
    review_status:Literal["pending","cleared","disqualified"]="pending"
    review_note:str=Field(default="",max_length=5000)

def ensure_schema(c):
    if not one(c,"SELECT table_name FROM information_schema.tables WHERE table_schema=DATABASE() AND table_name='recruitment_exam_otp_limits'"):
        raise HTTPException(503,"Install database/CV_Mapping_Examination_Setup.sql in MySQL Workbench first.")

def get_exam(c,eid=None,slug=None,lock=False):
    if eid is None and (not slug or not TOKEN.fullmatch(slug)):raise HTTPException(404,"Examination not found.")
    q="SELECT e.*,p.position_name FROM recruitment_exams e JOIN positions p ON p.id=e.position_id WHERE "
    q+= "e.id=:id" if eid is not None else "e.public_token=:slug"
    if lock:q+=" FOR UPDATE"
    e=one(c,q,id=eid,slug=slug)
    if not e:raise HTTPException(404,"Examination not found.")
    return e

def questions(c,eid,owner_view=False):
    out=rows(c,"SELECT * FROM recruitment_exam_questions WHERE exam_id=:e ORDER BY display_order",e=eid)
    for q in out:
        q["options"]=load(q.pop("options_json")) or []
        q["grid_rows"]=load(q.pop("rows_json")) or []
        key=load(q.pop("correct_json"))
        if owner_view:q["correct_answer"]=key
    return out

def exam_summary(e):
    return {**{k:e[k] for k in ("id","title","position_id","position_name","instructions","duration_minutes","exam_status","require_proctoring")},
            "opens_at":iso(e["opens_at"]),"closes_at":iso(e["closes_at"])}

def validate_position(c,pid):
    if not one(c,"SELECT id FROM positions WHERE id=:p AND position_status='active'",p=pid):
        raise HTTPException(400,"Select an active position.")

def write_questions(c,eid,spec):
    for i,q in enumerate(spec.questions):
        run(c,"""INSERT INTO recruitment_exam_questions(exam_id,display_order,question_type,question_text,image_data,options_json,rows_json,correct_json,marks,is_required)
          VALUES(:e,:i,:t,:q,:image,:o,:r,:a,:m,:required)""",e=eid,i=i,t=q.question_type,q=q.question_text,image=q.image_data,
          o=dump(q.options),r=dump(q.grid_rows),a=dump(q.correct_answer),m=q.marks,required=q.is_required)

def mapped_candidates(c,pid):
    """Latest completed assessment per CV, with single-position assignment verified by mapping logic.
    Snapshot email identities, not historic rows or raw comparisons."""
    batch_ids=rows(c,"SELECT DISTINCT batch_id FROM batch_positions WHERE position_id=:p ORDER BY batch_id DESC",p=pid)
    latest={}
    for d in rows(c,"SELECT document_id,MAX(batch_id) AS batch_id FROM cv_jobs WHERE job_status='completed' GROUP BY document_id"):
        latest[d["document_id"]]=d["batch_id"]
    accepted={};missing=0;duplicate=0
    for b in batch_ids:
        bid=b["batch_id"];assessments=batch_assignments(c,bid)
        for d in rows(c,"""SELECT bd.document_id,cd.candidate_id,cc.full_name,cc.email,
           bp.position_version_id FROM batch_documents bd
           JOIN cv_documents cd ON cd.id=bd.document_id
           JOIN candidates ca ON ca.id=cd.candidate_id AND ca.profile_status='active'
           LEFT JOIN candidate_contacts cc ON cc.candidate_id=cd.candidate_id
           JOIN batch_positions bp ON bp.batch_id=bd.batch_id AND bp.position_id=:p
           WHERE bd.batch_id=:b""",p=pid,b=bid):
            a=assessments.get(d["document_id"],{}).get("winner")
            if latest.get(d["document_id"])!=bid or not a or a["position_version_id"]!=d["position_version_id"]:continue
            try:email=normalize_email(d["email"] or "")
            except ValueError:missing+=1;continue
            if email in accepted:
                duplicate+=1
                # Ambiguous shared mailbox: exclude both distinct people instead of merging.
                if accepted[email] and accepted[email]["candidate_id"]!=d["candidate_id"]:accepted[email]=None
                continue
            accepted[email]={"candidate_id":d["candidate_id"],"candidate_name":d["full_name"],"email":email}
    return [x for x in accepted.values() if x],missing,duplicate

@router.get("")
def list_exams(_=Depends(owner)):
    with engine.begin() as c:
        ensure_schema(c)
        expire_due(c)
        result=rows(c,"""SELECT e.*,p.position_name,
          (SELECT COUNT(*) FROM recruitment_exam_invitees i WHERE i.exam_id=e.id) AS candidate_count,
          (SELECT COUNT(*) FROM recruitment_exam_invitees i WHERE i.exam_id=e.id AND i.attempt_status IN ('submitted','timed_out','review_required','withdrawn')) AS completed_count,
          (SELECT COUNT(*) FROM recruitment_exam_questions q WHERE q.exam_id=e.id) AS question_count
          FROM recruitment_exams e JOIN positions p ON p.id=e.position_id ORDER BY e.id DESC""")
        return [{**exam_summary(e),**{k:e[k] for k in ("candidate_count","completed_count","question_count")}} for e in result]

@router.get("/eligible/{pid}")
def eligible(pid:int,_=Depends(owner)):
    with engine.connect() as c:
        ensure_schema(c);validate_position(c,pid)
        people,missing,duplicate=mapped_candidates(c,pid)
        return {"candidates":people,"missing_email":missing,"duplicate_email":duplicate}

@router.post("",status_code=201)
def create(spec:ExamSpec,user=Depends(owner)):
    with engine.begin() as c:
        ensure_schema(c);validate_position(c,spec.position_id)
        eid=insert(c,"""INSERT INTO recruitment_exams(position_id,title,instructions,public_token,duration_minutes,opens_at,closes_at,require_proctoring,created_by)
          VALUES(:p,:t,:i,:token,:d,:o,:cl,:proctor,:u)""",p=spec.position_id,t=spec.title,i=spec.instructions,token=secrets.token_hex(32),
          d=spec.duration_minutes,o=utc(spec.opens_at),cl=utc(spec.closes_at),proctor=spec.require_proctoring,u=user["id"])
        write_questions(c,eid,spec)
    return {"id":eid}

@router.put("/{eid}")
def update(eid:int,spec:ExamSpec,_=Depends(owner)):
    with engine.begin() as c:
        ensure_schema(c);e=get_exam(c,eid=eid,lock=True)
        if e["exam_status"]!="draft":raise HTTPException(409,"Published exams are immutable.")
        validate_position(c,spec.position_id)
        run(c,"""UPDATE recruitment_exams SET position_id=:p,title=:t,instructions=:i,duration_minutes=:d,opens_at=:o,closes_at=:cl,require_proctoring=:pr WHERE id=:e""",
            e=eid,p=spec.position_id,t=spec.title,i=spec.instructions,d=spec.duration_minutes,o=utc(spec.opens_at),cl=utc(spec.closes_at),pr=spec.require_proctoring)
        run(c,"DELETE FROM recruitment_exam_questions WHERE exam_id=:e",e=eid)
        write_questions(c,eid,spec)
    return {"id":eid}

def origin_url(request):
    origin=s.exam_public_url or request.headers.get("origin") or str(request.base_url).rstrip("/")
    u=urlsplit(origin)
    if u.scheme not in {"https","http"} or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise HTTPException(400,"Configure EXAM_PUBLIC_URL as a valid web origin.")
    if u.scheme!="https" and u.hostname not in {"localhost","127.0.0.1","::1"}:
        raise HTTPException(400,"Use an HTTPS examination origin.")
    return origin.rstrip("/")

@router.post("/{eid}/publish")
def publish(eid:int,request:Request,_=Depends(owner)):
    origin=origin_url(request)
    with engine.begin() as c:
        ensure_schema(c);e=get_exam(c,eid=eid,lock=True)
        if e["exam_status"]!="draft":raise HTTPException(409,"Only a draft can be published.")
        validate_position(c,e["position_id"])
        if e["closes_at"]<=now():raise HTTPException(400,"The scheduled examination has already ended.")
        people,missing,duplicate=mapped_candidates(c,e["position_id"])
        if not people:raise HTTPException(400,"No uniquely mapped candidates with valid emails.")
        for p in people:
            run(c,"INSERT INTO recruitment_exam_invitees(exam_id,candidate_id,email,candidate_name) VALUES(:e,:c,:mail,:n)",
                e=eid,c=p["candidate_id"],mail=p["email"],n=p["candidate_name"])
        run(c,"UPDATE recruitment_exams SET exam_status='published' WHERE id=:e",e=eid)
        return {"candidate_count":len(people),"missing_email":missing,"duplicate_email":duplicate,
                "link":origin+"/exam/"+e["public_token"]}

def candidate_rows(c,eid):
    return rows(c,"""SELECT i.id,i.candidate_name,i.email,i.attempt_status,i.started_at,i.submitted_at,i.deadline_at,
        i.technical_violations,i.review_status,i.review_note,
        (SELECT COALESCE(SUM(a.awarded_marks),0) FROM recruitment_exam_answers a WHERE a.invitee_id=i.id) AS score,
        (SELECT COUNT(*) FROM recruitment_exam_answers a WHERE a.invitee_id=i.id AND a.awarded_marks IS NULL) AS pending_grading,
        (SELECT COUNT(*) FROM recruitment_exam_events ev WHERE ev.invitee_id=i.id AND ev.event_type='gaze_away') AS gaze_alerts,
        (SELECT COUNT(*) FROM recruitment_exam_events ev WHERE ev.invitee_id=i.id AND ev.event_type IN ('face_absent','multiple_faces')) AS face_alerts
        FROM recruitment_exam_invitees i WHERE i.exam_id=:e ORDER BY i.candidate_name,i.id""",e=eid)

@router.get("/{eid}")
def detail_exam(eid:int,request:Request,_=Depends(owner)):
    with engine.begin() as c:
        ensure_schema(c);e=get_exam(c,eid=eid)
        expire_due(c,eid)
        qs=questions(c,eid,True)
        return {**exam_summary(e),"link":origin_url(request)+"/exam/"+e["public_token"] if e["exam_status"]!="draft" else None,
          "questions":qs,"candidates":candidate_rows(c,eid),"total_marks":sum(q["marks"] for q in qs),
          "smtp_configured":bool(s.smtp_user and s.smtp_password)}

@router.post("/{eid}/close")
def close_exam(eid:int,_=Depends(owner)):
    with engine.begin() as c:
        ensure_schema(c);e=get_exam(c,eid=eid,lock=True)
        if e["exam_status"]!="published":raise HTTPException(409,"Only published examinations can be closed.")
        run(c,"UPDATE recruitment_exams SET exam_status='closed' WHERE id=:e",e=eid)
        for i in rows(c,"SELECT * FROM recruitment_exam_invitees WHERE exam_id=:e AND attempt_status='in_progress' FOR UPDATE",e=eid):
            finish_attempt(c,i,"timed_out")
    return {"ok":True}

def send_code(email,code,title):
    if not s.smtp_user or not s.smtp_password:raise HTTPException(503,"Examination email sender is not configured.")
    msg=EmailMessage()
    msg["Subject"]="Your examination verification code"
    msg["From"]=s.smtp_user;msg["To"]=email
    msg.set_content(f"Your verification code for {title} is {code}. It expires in 10 minutes. If you did not request this code, ignore this message.")
    try:
        if s.smtp_port==465:
            with smtplib.SMTP_SSL(s.smtp_host,s.smtp_port,timeout=15,context=ssl.create_default_context()) as conn:
                conn.login(s.smtp_user,s.smtp_password);conn.send_message(msg)
        else:
            with smtplib.SMTP(s.smtp_host,s.smtp_port,timeout=15) as conn:
                conn.ehlo();conn.starttls(context=ssl.create_default_context());conn.ehlo()
                conn.login(s.smtp_user,s.smtp_password);conn.send_message(msg)
    except (OSError,smtplib.SMTPException):raise HTTPException(503,"Unable to deliver the code. Contact the examination administrator.") from None

def throttle_otp(c,eid,request):
    ip=request.client.host if request.client else "unknown"
    key=digest("otp-ip:"+ip)
    t=now()
    run(c,"INSERT IGNORE INTO recruitment_exam_otp_limits(exam_id,source_digest,window_at) VALUES(:e,:k,:t)",e=eid,k=key,t=t)
    r=one(c,"SELECT * FROM recruitment_exam_otp_limits WHERE exam_id=:e AND source_digest=:k FOR UPDATE",e=eid,k=key)
    n=r["request_count"] if r["window_at"]>t-timedelta(minutes=10) else 0
    if n>=30:raise HTTPException(429,"Too many verification requests. Try again later.")
    run(c,"UPDATE recruitment_exam_otp_limits SET request_count=:n,window_at=:t WHERE exam_id=:e AND source_digest=:k",
        n=n+1,t=r["window_at"] if n else t,e=eid,k=key)

def verify_window(e):
    if e["exam_status"]!="published" or now()>=e["closes_at"]:
        raise HTTPException(409,"This examination is not open for access.")

@public.get("/{slug}/info")
def info(slug:str):
    with engine.connect() as c:
        ensure_schema(c);e=get_exam(c,slug=slug)
        if e["exam_status"]=="draft":raise HTTPException(404,"Examination not found.")
        return {**exam_summary(e),"server_now":iso(now())}

@public.post("/{slug}/request-otp")
def request_otp(slug:str,spec:EmailInput,request:Request):
    try:email=normalize_email(spec.email)
    except ValueError:raise HTTPException(422,"Enter a valid email address.") from None
    if not s.smtp_user or not s.smtp_password:raise HTTPException(503,"Examination email sender is not configured.")
    code=None
    with engine.begin() as c:
        ensure_schema(c);e=get_exam(c,slug=slug);verify_window(e);throttle_otp(c,e["id"],request)
        i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE exam_id=:e AND email=:mail FOR UPDATE",e=e["id"],mail=email)
        t=now()
        if i and i["attempt_status"] not in TERMINAL:
            n=i["otp_send_count"] if i["otp_window_at"] and i["otp_window_at"]>t-timedelta(hours=1) else 0
            if n<6 and (not i["otp_sent_at"] or i["otp_sent_at"]<=t-timedelta(seconds=60)):
                code=f"{secrets.randbelow(1000000):06}"
                run(c,"""UPDATE recruitment_exam_invitees SET otp_digest=:d,otp_expires_at=:exp,otp_sent_at=:t,
                  otp_window_at=:w,otp_send_count=:n,otp_fail_count=0 WHERE id=:id""",d=digest(f"otp:{i['id']}:{code}"),exp=t+timedelta(minutes=10),
                    t=t,w=i["otp_window_at"] if n else t,n=n+1,id=i["id"])
    if code is not None:send_code(email,code,e["title"])
    # Same response for non-whitelisted addresses and throttled known addresses.
    return {"message":"If this email is eligible, a verification code has been sent. Wait 60 seconds before requesting another."}

@public.post("/{slug}/verify-otp")
def verify_otp(slug:str,spec:OTPInput,request:Request,response:Response):
    try:email=normalize_email(spec.email)
    except ValueError:raise HTTPException(422,"Enter a valid email address.") from None
    token=None
    with engine.begin() as c:
        ensure_schema(c);e=get_exam(c,slug=slug);verify_window(e);throttle_otp(c,e["id"],request)
        i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE exam_id=:e AND email=:mail FOR UPDATE",e=e["id"],mail=email)
        t=now()
        if i and i["otp_digest"] and i["otp_expires_at"] and t<i["otp_expires_at"] and i["otp_fail_count"]<5 and i["attempt_status"] not in TERMINAL:
            if hmac.compare_digest(i["otp_digest"],digest(f"otp:{i['id']}:{spec.code}")):
                token=secrets.token_hex(32)
                run(c,"""UPDATE recruitment_exam_invitees SET otp_digest=NULL,otp_expires_at=NULL,session_digest=:d,
                  session_expires_at=:exp WHERE id=:id""",d=digest("session:"+token),exp=e["closes_at"]+timedelta(days=1),id=i["id"])
            else:run(c,"UPDATE recruitment_exam_invitees SET otp_fail_count=otp_fail_count+1 WHERE id=:id",id=i["id"])
    if not token:raise HTTPException(401,"Invalid or expired verification code.")
    response.set_cookie(SESSION,token,httponly=True,secure=s.cookie_secure,samesite="strict",
        path=f"/api/exam-access/{slug}",max_age=max(60,int((e["closes_at"]+timedelta(days=1)-now()).total_seconds())))
    return {"verified":True}

def get_session(c,slug,request):
    e=get_exam(c,slug=slug)
    token=request.cookies.get(SESSION,"")
    if not TOKEN.fullmatch(token):raise HTTPException(401,"Verify your registered email.")
    i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE exam_id=:e AND session_digest=:d FOR UPDATE",e=e["id"],d=digest("session:"+token))
    if not i or not i["session_expires_at"] or i["session_expires_at"]<=now():raise HTTPException(401,"Verification expired.")
    if i["attempt_status"]=="in_progress" and (i["deadline_at"]<=now() or e["exam_status"]=="closed"):
        finish_attempt(c,i,"timed_out")
        i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE id=:id",id=i["id"])
    return e,i

def state(c,e,i):
    result={**exam_summary(e),"candidate_name":i["candidate_name"],"attempt_status":i["attempt_status"],
        "deadline_at":iso(i["deadline_at"]),"server_now":iso(now()),"technical_violations":i["technical_violations"]}
    if i["attempt_status"]=="in_progress":
        result["questions"]=questions(c,e["id"])
        result["answers"]={str(a["question_id"]):load(a["answer_json"]) for a in rows(c,"SELECT question_id,answer_json FROM recruitment_exam_answers WHERE invitee_id=:i",i=i["id"])}
    return result

@public.get("/{slug}/session")
def session(slug:str,request:Request):
    with engine.begin() as c:
        ensure_schema(c);e,i=get_session(c,slug,request)
        return state(c,e,i)

@public.post("/{slug}/start")
def start(slug:str,spec:StartInput,request:Request):
    with engine.begin() as c:
        ensure_schema(c);e,i=get_session(c,slug,request)
        if i["attempt_status"] in TERMINAL:return state(c,e,i)
        verify_window(e)
        t=now()
        if t<e["opens_at"]:raise HTTPException(409,"The examination has not started yet.")
        if not spec.consent:raise HTTPException(400,"Review the examination rules and consent before starting.")
        if e["require_proctoring"] and not all((spec.camera_ready,spec.microphone_ready,spec.fullscreen_ready,spec.tracking_ready)):
            raise HTTPException(400,"Complete the device and fullscreen checks.")
        if i["attempt_status"]=="invited":
            deadline=min(t+timedelta(minutes=e["duration_minutes"]),e["closes_at"])
            run(c,"""UPDATE recruitment_exam_invitees SET consent_at=:t,started_at=:t,deadline_at=:d,attempt_status='in_progress'
              WHERE id=:i""",t=t,d=deadline,i=i["id"])
            i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE id=:id",id=i["id"])
        return state(c,e,i)

def persist_answers(c,e,i,supplied):
    qs={q["id"]:q for q in questions(c,e["id"])}
    for qid,value in supplied.items():
        q=qs.get(qid)
        if not q:raise HTTPException(422,"Invalid question.")
        try:v=normalize_answer(q["question_type"],value,q["options"],q["grid_rows"])
        except ValueError as ex:raise HTTPException(422,str(ex)) from None
        run(c,"""INSERT INTO recruitment_exam_answers(invitee_id,exam_id,question_id,answer_json)
          VALUES(:i,:e,:q,:a) ON DUPLICATE KEY UPDATE answer_json=:a""",i=i["id"],e=e["id"],q=qid,a=dump(v))

def complete_required(q,v):
    if not nonempty(v):return False
    return set(v)==set(q["grid_rows"]) if q["question_type"] in GRIDS else True

def auto_mark(q,value):
    if not nonempty(value):return Decimal(0)
    key=q["correct_answer"]
    if key is None:return None
    if q["question_type"]=="short":return q["marks"] if str(value).strip().casefold()==str(key).strip().casefold() else Decimal(0)
    return q["marks"] if value==key else Decimal(0)

def finish_attempt(c,i,status):
    if i["attempt_status"]!="in_progress":return
    answers={a["question_id"]:load(a["answer_json"]) for a in rows(c,"SELECT question_id,answer_json FROM recruitment_exam_answers WHERE invitee_id=:i",i=i["id"])}
    for q in questions(c,i["exam_id"],True):
        value=answers.get(q["id"]);marks=auto_mark(q,value)
        run(c,"""INSERT INTO recruitment_exam_answers(invitee_id,exam_id,question_id,answer_json,awarded_marks)
          VALUES(:i,:e,:q,:a,:m) ON DUPLICATE KEY UPDATE awarded_marks=:m""",i=i["id"],e=i["exam_id"],q=q["id"],a=dump(value),m=marks)
    run(c,"UPDATE recruitment_exam_invitees SET attempt_status=:s,submitted_at=:t WHERE id=:i",s=status,t=now(),i=i["id"])

def expire_due(c,eid=None):
    # SKIP LOCKED permits concurrent candidates and scheduler without a global lock.
    for i in rows(c,"""SELECT i.* FROM recruitment_exam_invitees i WHERE i.attempt_status='in_progress'
       AND i.deadline_at<=:t AND (:e IS NULL OR i.exam_id=:e) ORDER BY i.id LIMIT 100 FOR UPDATE SKIP LOCKED""",t=now(),e=eid):
        finish_attempt(c,i,"timed_out")

def expiry_loop(stop):
    import logging
    logger=logging.getLogger("exam.expiry")
    while not stop.wait(5):
        try:
            with engine.begin() as c:
                ensure_schema(c);expire_due(c)
        except HTTPException:pass # owner may not have imported the additive SQL yet
        except Exception:logger.warning("Examination deadline sweep will retry.")

@public.post("/{slug}/answers")
def save_answers(slug:str,spec:AnswerInput,request:Request):
    with engine.begin() as c:
        ensure_schema(c);e,i=get_session(c,slug,request)
        if i["attempt_status"]=="in_progress":persist_answers(c,e,i,spec.answers)
        return {"attempt_status":i["attempt_status"],"server_now":iso(now()),"deadline_at":iso(i["deadline_at"])}

@public.post("/{slug}/submit")
def submit(slug:str,spec:AnswerInput,request:Request):
    with engine.begin() as c:
        ensure_schema(c);e,i=get_session(c,slug,request)
        if i["attempt_status"]=="in_progress":
            persist_answers(c,e,i,spec.answers)
            answers={a["question_id"]:load(a["answer_json"]) for a in rows(c,"SELECT question_id,answer_json FROM recruitment_exam_answers WHERE invitee_id=:i",i=i["id"])}
            missing=[q["display_order"]+1 for q in questions(c,e["id"]) if q["is_required"] and not complete_required(q,answers.get(q["id"]))]
            if missing:raise HTTPException(422,"Complete required questions: "+", ".join(map(str,missing)))
            finish_attempt(c,i,"submitted")
            i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE id=:i",i=i["id"])
        return state(c,e,i)

@public.post("/{slug}/withdraw")
def withdraw(slug:str,spec:AnswerInput,request:Request):
    with engine.begin() as c:
        ensure_schema(c);e,i=get_session(c,slug,request)
        if i["attempt_status"]=="in_progress":
            persist_answers(c,e,i,spec.answers)
            finish_attempt(c,i,"withdrawn")
            i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE id=:i",i=i["id"])
        return state(c,e,i)

@public.post("/{slug}/event")
def event(slug:str,spec:EventInput,request:Request):
    with engine.begin() as c:
        ensure_schema(c);e,i=get_session(c,slug,request)
        if i["attempt_status"]!="in_progress" or not e["require_proctoring"]:
            return {"attempt_status":i["attempt_status"],"technical_violations":i["technical_violations"]}
        prev=one(c,"SELECT id FROM recruitment_exam_events WHERE invitee_id=:i AND event_ref=:ref",i=i["id"],ref=str(spec.event_ref))
        if prev:
            if spec.duration_ms is not None:
                run(c,"UPDATE recruitment_exam_events SET duration_ms=GREATEST(COALESCE(duration_ms,0),:ms) WHERE id=:id AND event_type=:ty",ms=spec.duration_ms,id=prev["id"],ty=spec.event_type)
            return {"attempt_status":i["attempt_status"],"technical_violations":i["technical_violations"]}
        # Combine related visibility/fullscreen events in a five-second window.
        # Client telemetry is advisory, never proof of cheating or a final hiring decision.
        counted=spec.event_type in TECHNICAL and not one(c,"""SELECT id FROM recruitment_exam_events
          WHERE invitee_id=:i AND counted=1 AND created_at>=:t LIMIT 1""",i=i["id"],t=now()-timedelta(seconds=5))
        # Suppress high-frequency duplicate gaze/face alerts and prevent event flooding.
        if not counted and one(c,"""SELECT id FROM recruitment_exam_events WHERE invitee_id=:i AND event_type=:ty
             AND created_at>=:t LIMIT 1""",i=i["id"],ty=spec.event_type,t=now()-timedelta(seconds=3)):
            return {"attempt_status":i["attempt_status"],"technical_violations":i["technical_violations"]}
        run(c,"INSERT INTO recruitment_exam_events(invitee_id,event_ref,event_type,counted,duration_ms) VALUES(:i,:ref,:ty,:counted,:ms)",
            i=i["id"],ref=str(spec.event_ref),ty=spec.event_type,counted=counted,ms=spec.duration_ms)
        if counted:
            i["technical_violations"]+=1
            run(c,"UPDATE recruitment_exam_invitees SET technical_violations=:n WHERE id=:i",n=i["technical_violations"],i=i["id"])
            if i["technical_violations"]>=4:
                finish_attempt(c,i,"review_required")
                i["attempt_status"]="review_required"
        return {"attempt_status":i["attempt_status"],"technical_violations":i["technical_violations"]}

@router.get("/{eid}/candidates/{iid}")
def candidate_review(eid:int,iid:int,_=Depends(owner)):
    with engine.begin() as c:
        ensure_schema(c);e=get_exam(c,eid=eid);expire_due(c,eid)
        i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE exam_id=:e AND id=:i",e=eid,i=iid)
        if not i:raise HTTPException(404,"Candidate not found.")
        a={x["question_id"]:x for x in rows(c,"SELECT question_id,answer_json,awarded_marks FROM recruitment_exam_answers WHERE invitee_id=:i",i=iid)}
        qs=questions(c,eid,True)
        for q in qs:
            ans=a.get(q["id"],{})
            q["answer"]=load(ans.get("answer_json"));q["awarded_marks"]=ans.get("awarded_marks")
        events=rows(c,"SELECT event_type,counted,duration_ms,created_at FROM recruitment_exam_events WHERE invitee_id=:i ORDER BY id DESC LIMIT 1000",i=iid)
        return {"candidate":next(r for r in candidate_rows(c,eid) if r["id"]==iid),"questions":qs,"events":events}

@router.put("/{eid}/candidates/{iid}")
def grade(eid:int,iid:int,spec:GradeInput,user=Depends(owner)):
    with engine.begin() as c:
        ensure_schema(c);get_exam(c,eid=eid)
        i=one(c,"SELECT * FROM recruitment_exam_invitees WHERE exam_id=:e AND id=:i FOR UPDATE",e=eid,i=iid)
        if not i:raise HTTPException(404,"Candidate not found.")
        if i["attempt_status"] not in TERMINAL:raise HTTPException(409,"The examination has not finished.")
        qs={q["id"]:q for q in questions(c,eid,True)}
        for qid,mark in spec.marks.items():
            q=qs.get(qid)
            if not q or q["correct_answer"] is not None or not mark.is_finite() or mark<0 or mark>q["marks"] or mark!=mark.quantize(Decimal(".01")):
                raise HTTPException(422,"Invalid manual mark.")
            run(c,"UPDATE recruitment_exam_answers SET awarded_marks=:m,graded_by=:u WHERE invitee_id=:i AND question_id=:q",
                m=mark,u=user["id"],i=iid,q=qid)
        if spec.review_status=="disqualified" and not spec.review_note.strip():raise HTTPException(422,"Record the reviewed reason for disqualification.")
        run(c,"UPDATE recruitment_exam_invitees SET review_status=:s,review_note=:n WHERE id=:i",
            s=spec.review_status,n=spec.review_note,i=iid)
    return {"ok":True}

@router.get("/{eid}/export")
def export(eid:int,_=Depends(owner)):
    from openpyxl import Workbook
    from openpyxl.styles import Font,PatternFill
    from openpyxl.utils import get_column_letter
    with engine.begin() as c:
        ensure_schema(c);get_exam(c,eid=eid);expire_due(c,eid)
        people=candidate_rows(c,eid)
        qs=questions(c,eid,True);total=sum(q["marks"] for q in qs)
        wb=Workbook();sheet=wb.active;sheet.title="Results"
        sheet.append(["Candidate","Email","Attempt status","Marks awarded","Maximum marks","Pending grading","Technical events","Gaze alerts","Face alerts","Review status","Review notes"])
        for i in people:
            sheet.append([xcell(i["candidate_name"]),xcell(i["email"]),i["attempt_status"],float(i["score"]),float(total),i["pending_grading"],i["technical_violations"],i["gaze_alerts"],i["face_alerts"],i["review_status"],xcell(i["review_note"])])
        a=wb.create_sheet("Answers");a.append(["Candidate email","Question","Answer","Marks","Maximum"])
        for r in rows(c,"""SELECT i.email,q.question_text,q.marks,a.answer_json,a.awarded_marks FROM recruitment_exam_answers a
           JOIN recruitment_exam_invitees i ON i.id=a.invitee_id JOIN recruitment_exam_questions q ON q.id=a.question_id
           WHERE a.exam_id=:e ORDER BY i.id,q.display_order""",e=eid):
            a.append([xcell(r["email"]),xcell(r["question_text"]),xcell(load(r["answer_json"])),float(r["awarded_marks"]) if r["awarded_marks"] is not None else None,float(r["marks"])])
        ev=wb.create_sheet("Monitoring events");ev.append(["Candidate email","Event","Counted rule event","Duration (ms)","Recorded (UTC)"])
        for r in rows(c,"""SELECT i.email,ev.event_type,ev.counted,ev.duration_ms,ev.created_at FROM recruitment_exam_events ev
            JOIN recruitment_exam_invitees i ON i.id=ev.invitee_id WHERE i.exam_id=:e ORDER BY ev.id""",e=eid):
            ev.append([xcell(r["email"]),r["event_type"],bool(r["counted"]),r["duration_ms"],iso(r["created_at"])])
        for sh in wb:
            sh.freeze_panes="A2";sh.auto_filter.ref=sh.dimensions
            for cell in sh[1]:cell.font=Font(bold=True,color="FFFFFF");cell.fill=PatternFill("solid",fgColor="24645A")
            for n in range(1,sh.max_column+1):sh.column_dimensions[get_column_letter(n)].width=24
        data=io.BytesIO();wb.save(data);data.seek(0)
    return StreamingResponse(data,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition":f'attachment; filename="Exam_{eid}_results.xlsx"'})
