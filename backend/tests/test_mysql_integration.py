"""Opt-in against a freshly imported, disposable cv_mapping_test database."""
import io
import os
import uuid
from dataclasses import replace
from unittest.mock import patch
import pytest
from docx import Document
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from app import main,worker,ai,documents,auth,batches
from app.config import settings as s
from app.db import engine,insert,one,run,verify_schema

pytestmark=pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS")!="1",reason="Requires a disposable MySQL database with schema imported")

@pytest.fixture(autouse=True)
def isolate_catalog():
    assert s.db_name.startswith("cv_mapping_test")
    with engine.begin() as c:
        run(c,"UPDATE positions SET position_status='archived' WHERE position_status='active'")

def test_real_schema_workflow(tmp_path):
    assert s.db_name.startswith("cv_mapping_test"),"Use a disposable test database."
    verify_schema()
    cfg=replace(s,secret="test-secret-"*5,worker=False,storage=tmp_path)
    email=f"test-{uuid.uuid4().hex}@example.com"; password="test-password-1234"
    with engine.begin() as c:
        insert(c,"INSERT INTO app_users(full_name,email,password_hash,role) VALUES('Synthetic Owner',:e,:p,'owner')",e=email,p=auth.hash_password(password))
    with patch.object(main,"s",cfg),patch.object(auth,"s",cfg),patch.object(documents,"s",cfg),patch.object(worker,"s",cfg),patch.object(batches,"s",cfg):
        with TestClient(main.app) as client:
            assert client.post("/api/auth/login",json={"email":email,"password":password}).status_code==200
            p=client.post("/api/positions",json={"position_name":"Synthetic Engineer","fields":[{"field_key":"education","field_label":"Education"}],"criteria":[{"criterion_key":"skill","criterion_label":"Python","requirement_text":"Python"}]}).json()
            d=Document();d.add_paragraph("Name: Synthetic Candidate\nBSc in CSE. Python.");b=io.BytesIO();d.save(b)
            r=client.post("/api/batches",data={"batch_name":"Synthetic batch"},files=[("files",("test.docx",b.getvalue(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document"))])
            assert r.status_code==201,r.text
            bid=r.json()["batch_id"]
            # Process the exact test job on the disposable DB; mocked external call.
            job=worker.claim();assert job["batch_id"]==bid
            response={"positions":[{"position_version_id":p["version_id"],"fields":[{"field_id":p["fields"][0]["id"],"value":"BSc in CSE","quote":"BSc in CSE"}],"criteria":[{"criterion_id":p["criteria"][0]["id"],"status":"documented","quote":"Python"}]}]}
            def respond(job,text,positions):
                return {"positions":[{"position_version_id":p["position_version_id"],
                    "fields":[f for f in response["positions"][0]["fields"] if f["field_id"] in {x["field_id"] for x in p["fields"]}],
                    "criteria":[k for k in response["positions"][0]["criteria"] if k["criterion_id"] in {x["criterion_id"] for x in p["criteria"]}]} for p in positions]}
            with patch.object(ai,"call",side_effect=respond):worker.process(job)
            result=client.get(f"/api/batches/{bid}/positions/{p['version_id']}/results").json()
            m=result["candidates"][0];assert m["values"][str(p["fields"][0]["id"])]["effective_value"]=="BSc in CSE"
            r=client.put(f"/api/mappings/{m['mapping_id']}/review",json={"row_version":m["row_version"],"review_status":"confirmed","values":[]})
            assert r.status_code==200,r.text
            excel=client.get(f"/api/batches/{bid}/export");assert excel.status_code==200
            assert load_workbook(io.BytesIO(excel.content)).active["D2"].value=="BSc in CSE"

def test_single_assignment_workflow(tmp_path):
    assert s.db_name.startswith("cv_mapping_test"),"Use a disposable test database."
    tag=uuid.uuid4().hex
    cfg=replace(s,secret="test-assignment-secret-"*4,worker=False,storage=tmp_path)
    email=f"mapping-{tag}@example.com"; password="test-password-1234"
    with engine.begin() as c:
        insert(c,"INSERT INTO app_users(full_name,email,password_hash,role) VALUES('Synthetic Owner',:e,:p,'owner')",e=email,p=auth.hash_password(password))
    with patch.object(main,"s",cfg),patch.object(auth,"s",cfg),patch.object(documents,"s",cfg),patch.object(worker,"s",cfg),patch.object(batches,"s",cfg):
        with TestClient(main.app) as client:
            assert client.post("/api/auth/login",json={"email":email,"password":password}).status_code==200
            specs=[]
            for name,essential,preferred in [("Python FastAPI","PYTHON","FASTAPI"),("Python Django","PYTHON","DJANGO"),("Welder","WELDING","SAFETY")]:
                p=client.post("/api/positions",json={"position_name":name,"fields":[{"field_key":"name","field_label":"Name","profile_source_key":"full_name"}],
                    "criteria":[{"criterion_key":"essential","criterion_label":essential,"requirement_text":essential,"is_essential":True},
                                {"criterion_key":"preferred","criterion_label":preferred,"requirement_text":preferred,"is_essential":False}]})
                assert p.status_code==201,p.text
                specs.append(p.json())
            uploads=[]
            for i,skills in enumerate(["PYTHON FASTAPI","WELDING","GRAPHIC DESIGN","PYTHON FASTAPI DJANGO"]):
                d=Document();d.add_paragraph(f"Name: Synthetic Candidate\nSkills: {skills}\nSample {tag} {i}")
                b=io.BytesIO();d.save(b)
                uploads.append(("files",(f"cv-{i}.docx",b.getvalue(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document")))
            r=client.post("/api/batches",data={"batch_name":"Single mapping test"},files=uploads)
            assert r.status_code==201,r.text
            bid=r.json()["batch_id"]
            def model(job,text,positions):
                return {"positions":[{"position_version_id":p["position_version_id"],"fields":[],
                    "criteria":[{"criterion_id":k["criterion_id"],"status":"documented" if k["requirement"] in text else "not_mentioned",
                                 "quote":k["requirement"] if k["requirement"] in text else ""} for k in p["criteria"]]} for p in positions]}
            with patch.object(ai,"call",side_effect=model):
                for _ in uploads:
                    j=worker.claim();assert j["batch_id"]==bid
                    worker.process(j)
            result=client.get(f"/api/batches/{bid}").json()
            assert result["matched_count"]==2 and result["unmatched_count"]==2
            by_name={d["upload_filename"]:d for d in result["documents"]}
            assert by_name["cv-0.docx"]["assigned_position"]=="Python FastAPI"
            assert by_name["cv-1.docx"]["assigned_position"]=="Welder"
            for name in ("cv-2.docx","cv-3.docx"):
                assert by_name[name]["mapping_count"]==0 and by_name[name]["assignment_status"]=="unmatched"
            assert all(d["assessment_count"]==3 for d in result["documents"])
            for p,expected in zip(specs,[1,0,1]):
                r=client.get(f"/api/batches/{bid}/positions/{p['version_id']}/results")
                assert r.status_code==200,r.text
                assert len(r.json()["candidates"])==expected
            excel=client.get(f"/api/batches/{bid}/export?include_pending=true")
            assert excel.status_code==200,excel.text
            book=load_workbook(io.BytesIO(excel.content))
            assert book["Python FastAPI"].max_row==2 and book["Python Django"].max_row==1
            assert book["Unmatched CVs"].max_row==3
            # Tie remains unassigned until a human explicitly confirms ONE position.
            did=by_name["cv-3.docx"]["document_id"]
            evidence=client.get(f"/api/batches/{bid}/documents/{did}/assessments").json()["assessments"]
            assert len(evidence)==3 and not any(x["candidate"]["is_assigned"] for x in evidence)
            a,b=evidence[0]["candidate"],evidence[1]["candidate"]
            def confirm(m):
                return client.put(f"/api/mappings/{m['mapping_id']}/review",json={"row_version":m["row_version"],"review_status":"confirmed","values":[]})
            assert confirm(b).status_code==200
            assert confirm(a).status_code==409
            result=client.get(f"/api/batches/{bid}").json()
            assert result["matched_count"]==3 and result["unmatched_count"]==1


def test_105_positions_automatic_snapshot_and_resume(tmp_path):
    """Exercise >100 positions, a resumed quota pause, and winner-only fields."""
    cfg=replace(s,secret="test-large-catalog-"*4,worker=False,storage=tmp_path)
    email=f"large-{uuid.uuid4().hex}@example.com";password="test-password-1234"
    with engine.begin() as c:
        uid=insert(c,"INSERT INTO app_users(full_name,email,password_hash,role) VALUES('Synthetic Owner',:e,:p,'owner')",e=email,p=auth.hash_password(password))
    from app.positions import write_version
    from app.schemas import PositionSpec
    with engine.begin() as c:
        versions=[]
        for i in range(106):
            p=PositionSpec(position_name=f"Catalog role {i:03}",fields=[
                {"field_key":"name","field_label":"Candidate Name"},
                {"field_key":"qualification","field_label":"Qualification"}],
                criteria=[{"criterion_key":"qualification","criterion_label":"Qualification","requirement_text":f"UNIQUE-SKILL-{i:03}","is_essential":True}])
            pid=insert(c,"INSERT INTO positions(position_code,position_name,created_by) VALUES(:code,:n,:u)",code=uuid.uuid4().hex[:20],n=p.position_name,u=uid)
            versions.append(write_version(c,pid,p,uid))
            if i==105:run(c,"UPDATE positions SET position_status='archived' WHERE id=:p",p=pid)
    with patch.object(main,"s",cfg),patch.object(auth,"s",cfg),patch.object(documents,"s",cfg),patch.object(worker,"s",cfg),patch.object(batches,"s",cfg):
        with TestClient(main.app) as client:
            assert client.post("/api/auth/login",json={"email":email,"password":password}).status_code==200
            d=Document();d.add_paragraph("Name: Synthetic Catalog Candidate\nQualification: UNIQUE-SKILL-104")
            b=io.BytesIO();d.save(b);upload=[("files",("catalog.docx",b.getvalue(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document"))]
            # Legacy client may send a subset: backend still uses the entire catalog.
            r=client.post("/api/batches",data={"position_version_ids":str([versions[0]])},files=upload)
            assert r.status_code==201,r.text
            assert r.json()["position_count"]==105
            bid=r.json()["batch_id"]
            seen=[];field_calls=[];interrupted=False
            def model(job,text,positions):
                nonlocal interrupted
                if len(seen)==8 and not interrupted:
                    interrupted=True
                    raise ai.RetryJob("RATE_WAIT","Test quota pause",1,quota=True)
                result=[]
                for p in positions:
                    if p["criteria"]:seen.append(p["position_version_id"])
                    if p["fields"]:field_calls.append(p["position_version_id"])
                    result.append({"position_version_id":p["position_version_id"],
                      "fields":[{"field_id":f["field_id"],"value":"UNIQUE-SKILL-104","quote":"UNIQUE-SKILL-104"} for f in p["fields"]],
                      "criteria":[{"criterion_id":k["criterion_id"],"status":"documented" if k["requirement"] in text else "not_mentioned","quote":k["requirement"] if k["requirement"] in text else ""} for k in p["criteria"]]})
                return {"positions":result}
            with patch.object(ai,"call",side_effect=model):
                j=worker.claim();assert j["batch_id"]==bid
                with pytest.raises(ai.RetryJob) as exc:worker.process(j)
                worker.fail(j,exc.value)
                state=client.get(f"/api/batches/{bid}").json()
                assert state["matched_count"]==0 and state["unmatched_count"]==0
                assert client.get(f"/api/batches/{bid}/positions/{versions[0]}/results").json()["candidates"]==[]
                with engine.begin() as c:
                    run(c,"UPDATE cv_jobs SET next_attempt_at=UTC_TIMESTAMP(6) WHERE batch_id=:b",b=bid)
                j=worker.claim();assert j["batch_id"]==bid
                worker.process(j)
            assert interrupted and sorted(seen)==sorted(versions[:105])
            assert field_calls==[versions[104]]
            result=client.get(f"/api/batches/{bid}").json()
            assert len(result["positions"])==105
            assert result["matched_count"]==1 and result["documents"][0]["assigned_position_version_id"]==versions[104]
            r=client.get(f"/api/batches/{bid}/positions/{versions[104]}/results").json()
            assert len(r["candidates"])==1
            assert {v["effective_value"] for v in r["candidates"][0]["values"].values()}=={"Synthetic Catalog Candidate","UNIQUE-SKILL-104"}
            excel=client.get(f"/api/batches/{bid}/export")
            assert excel.status_code==200
            book=load_workbook(io.BytesIO(excel.content))
            assert len(book.sheetnames)==108 and book["Catalog role 104"].max_row==2
