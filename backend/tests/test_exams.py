import io
import os
import uuid
from dataclasses import replace
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from unittest.mock import patch

import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app import exams,main,auth,worker,documents,batches,ai
from app.config import settings as s
from app.db import engine,insert,one,run

def test_question_contract():
    q=exams.Question(question_type="multiple",question_text="Select correct options",
        options=["A","B","C"],correct_answer=["B","A"],marks="2.50")
    assert q.correct_answer==["A","B"]
    assert exams.auto_mark({"question_type":"multiple","correct_answer":q.correct_answer,"marks":q.marks},["A","B"])==Decimal("2.50")
    assert exams.auto_mark({"question_type":"multiple","correct_answer":q.correct_answer,"marks":q.marks},["A"])==0
    p=exams.Question(question_type="descriptive",question_text="Explain",correct_answer="not used")
    assert p.correct_answer is None
    assert exams.auto_mark({"question_type":"descriptive","correct_answer":None,"marks":Decimal(3)},"Some text") is None
    for bad in ["A",["invalid"],["A","A"]]:
        with pytest.raises(ValueError):exams.normalize_answer("multiple",bad,["A","B"],[])
    assert exams.normalize_answer("multiple_grid",{"row":["B","A"]},["A","B"],["row"])=={"row":["A","B"]}
    assert not exams.complete_required({"question_type":"single_grid","grid_rows":["r1","r2"]},{"r1":"A"})
    with pytest.raises(ValueError):exams.Question(question_type="single",question_text="bad",options=["A","A"])
    with pytest.raises(ValueError):exams.valid_image("data:image/svg+xml;base64,PHN2Zz4=")

def test_public_contract_and_secrets():
    paths=main.app.openapi()["paths"]
    assert "/api/exam-access/{slug}/start" in paths
    assert "/api/exams/{eid}/export" in paths
    assert exams.normalize_email("  User@EXAMPLE.COM ")=="user@example.com"
    with patch.object(exams,"s",replace(s,secret="abc"*20)):
        assert exams.digest("otp:1:999999")!=exams.digest("otp:2:999999")
        assert len(exams.digest("secret"))==64

@pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS")!="1",reason="Disposable MySQL required")
def test_examination_end_to_end(tmp_path):
    assert s.db_name.startswith("cv_mapping_test")
    tag=uuid.uuid4().hex[:10]
    cfg=replace(s,secret="exam-test-secret-"*4,worker=False,exam_worker=False,storage=tmp_path,
        smtp_user="sender@example.com",smtp_password="test-only",exam_public_url="http://127.0.0.1:5173")
    owner_email=f"exam-owner-{tag}@example.com";password="test-password-1234"
    with engine.begin() as c:
        run(c,"UPDATE positions SET position_status='archived' WHERE position_status='active'")
        insert(c,"INSERT INTO app_users(full_name,email,password_hash,role) VALUES('Exam Owner',:e,:p,'owner')",e=owner_email,p=auth.hash_password(password))
    sent={}
    def send(email,code,title):sent[email]=code
    with patch.object(main,"s",cfg),patch.object(auth,"s",cfg),patch.object(exams,"s",cfg),patch.object(worker,"s",cfg),patch.object(documents,"s",cfg),patch.object(batches,"s",cfg),patch.object(exams,"send_code",side_effect=send):
        with TestClient(main.app) as admin:
            assert admin.post("/api/auth/login",json={"email":owner_email,"password":password}).status_code==200
            p=admin.post("/api/positions",json={"position_name":"Exam Mechanical","fields":[{"field_key":"name","field_label":"Name"},{"field_key":"email","field_label":"Email","data_type":"email"}],
                 "criteria":[{"criterion_key":"skill","criterion_label":"Welding","requirement_text":"WELDING","is_essential":True}]}).json()
            emails=[f"exam{i}-{tag}@example.com" for i in range(4)]
            uploads=[]
            for i,email in enumerate(emails):
                d=Document();d.add_paragraph(f"Name: Candidate Test {i}\n{email}\n"+("Skills: WELDING" if i<3 else "Skills: MARKETING"))
                b=io.BytesIO();d.save(b);uploads.append(("files",(f"exam-{i}.docx",b.getvalue(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document")))
            b=admin.post("/api/batches",data={"batch_name":"Exam candidates"},files=uploads)
            assert b.status_code==201,b.text
            bid=b.json()["batch_id"]
            def model(job,text,positions):
                return {"positions":[{"position_version_id":p["position_version_id"],"fields":[],
                    "criteria":[{"criterion_id":k["criterion_id"],"status":"documented" if k["requirement"] in text else "not_mentioned",
                              "quote":k["requirement"] if k["requirement"] in text else ""} for k in p["criteria"]]} for p in positions]}
            with patch.object(ai,"call",side_effect=model):
                for _ in uploads:
                    job=worker.claim();assert job["batch_id"]==bid;worker.process(job)
            t=datetime.now(timezone.utc)
            eligible=admin.get(f"/api/exams/eligible/{p['position_id']}").json()
            assert {x["email"] for x in eligible["candidates"]}==set(emails[:3])
            payload={"position_id":p["position_id"],"title":"Mechanical exam","instructions":"Complete the questions.",
                     "opens_at":(t-timedelta(minutes=5)).isoformat(),"closes_at":(t+timedelta(hours=1)).isoformat(),
                     "duration_minutes":20,"require_proctoring":True,"questions":[
                         {"question_type":"single","question_text":"Select A","options":["A","B"],"correct_answer":"A","marks":2},
                         {"question_type":"descriptive","question_text":"Explain welding","marks":3}]}
            r=admin.post("/api/exams",json=payload);assert r.status_code==201,r.text
            eid=r.json()["id"]
            r=admin.post(f"/api/exams/{eid}/publish");assert r.status_code==200,r.text
            assert r.json()["candidate_count"]==3
            slug=r.json()["link"].rsplit("/",1)[1];path="/api/exam-access/"+slug
            assert admin.put(f"/api/exams/{eid}",json=payload).status_code==409
            with TestClient(main.app) as c:
                assert c.get("/api/exams").status_code==401
                assert c.get(path+"/session").status_code==401
                assert c.post(path+"/request-otp",json={"email":emails[3]}).status_code==200
                assert emails[3] not in sent
            def login_candidate(c,email):
                assert c.post(path+"/request-otp",json={"email":email}).status_code==200
                assert email in sent
                wrong="000000" if sent[email]!="000000" else "111111"
                assert c.post(path+"/verify-otp",json={"email":email,"code":wrong}).status_code==401
                v=c.post(path+"/verify-otp",json={"email":email,"code":sent[email]})
                assert v.status_code==200,v.text
                assert c.post(path+"/verify-otp",json={"email":email,"code":sent[email]}).status_code==401
                sess=c.get(path+"/session").json()
                assert sess["attempt_status"]=="invited" and "questions" not in sess
                assert c.post(path+"/start",json={"consent":True}).status_code==400
                r=c.post(path+"/start",json={"consent":True,"camera_ready":True,"microphone_ready":True,"fullscreen_ready":True,"tracking_ready":True})
                assert r.status_code==200,r.text
                data=r.json()
                assert data["attempt_status"]=="in_progress"
                assert all("correct_answer" not in x and "correct_json" not in x for x in data["questions"])
                return [q["id"] for q in data["questions"]]
            with TestClient(main.app) as c:
                q1,q2=login_candidate(c,emails[0])
                assert c.post(path+"/answers",json={"answers":{str(q1):"B"}}).status_code==200
                assert c.get(path+"/session").json()["answers"][str(q1)]=="B"
                assert c.post(path+"/submit",json={"answers":{str(q1):"A"}}).status_code==422
                assert c.post(path+"/answers",json={"answers":{"999999":"A"}}).status_code==422
                r=c.post(path+"/submit",json={"answers":{str(q1):"A",str(q2):"Welding joins metal."}})
                assert r.status_code==200 and r.json()["attempt_status"]=="submitted",r.text
                assert c.post(path+"/answers",json={"answers":{str(q1):"B"}}).json()["attempt_status"]=="submitted"
            with TestClient(main.app) as c:
                q1,q2=login_candidate(c,emails[1])
                c.post(path+"/answers",json={"answers":{str(q1):"A"}})
                # Gaze reporting must NEVER terminate the attempt.
                for _ in range(5):
                    r=c.post(path+"/event",json={"event_type":"gaze_away","event_ref":str(uuid.uuid4()),"duration_ms":4000})
                    assert r.json()["technical_violations"]==0 and r.json()["attempt_status"]=="in_progress"
                ref=str(uuid.uuid4())
                r=c.post(path+"/event",json={"event_type":"tab_hidden","event_ref":ref})
                assert r.json()["technical_violations"]==1
                assert c.post(path+"/event",json={"event_type":"tab_hidden","event_ref":ref}).json()["technical_violations"]==1
                assert c.post(path+"/event",json={"event_type":"fullscreen_exit","event_ref":str(uuid.uuid4())}).json()["technical_violations"]==1
                for n in range(2,5):
                    with engine.begin() as db:run(db,"UPDATE recruitment_exam_events SET created_at=UTC_TIMESTAMP(6)-INTERVAL 10 SECOND WHERE invitee_id=(SELECT id FROM recruitment_exam_invitees WHERE exam_id=:e AND email=:m)",e=eid,m=emails[1])
                    r=c.post(path+"/event",json={"event_type":"fullscreen_exit","event_ref":str(uuid.uuid4())})
                    assert r.json()["technical_violations"]==n,r.text
                assert r.json()["attempt_status"]=="review_required"
            with TestClient(main.app) as c:
                q1,q2=login_candidate(c,emails[2])
                c.post(path+"/answers",json={"answers":{str(q1):"A"}})
                with engine.begin() as db:run(db,"UPDATE recruitment_exam_invitees SET deadline_at=UTC_TIMESTAMP(6)-INTERVAL 1 SECOND WHERE exam_id=:e AND email=:m",e=eid,m=emails[2])
                r=c.get(path+"/session");assert r.json()["attempt_status"]=="timed_out"
            d=admin.get(f"/api/exams/{eid}").json()
            first=next(x for x in d["candidates"] if x["email"]==emails[0])
            assert float(first["score"])==2 and first["pending_grading"]==1
            r=admin.put(f"/api/exams/{eid}/candidates/{first['id']}",json={"marks":{str(q2):2.5},"review_status":"cleared"})
            assert r.status_code==200,r.text
            d=admin.get(f"/api/exams/{eid}").json();first=next(x for x in d["candidates"] if x["email"]==emails[0])
            assert float(first["score"])==4.5 and first["pending_grading"]==0
            result=admin.get(f"/api/exams/{eid}/export");assert result.status_code==200,result.text
            book=load_workbook(io.BytesIO(result.content))
            assert book.sheetnames==["Results","Answers","Monitoring events"] and book["Results"].max_row==4
