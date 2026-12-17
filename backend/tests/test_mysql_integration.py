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
from app import main,worker,ai,documents,auth
from app.config import settings as s
from app.db import engine,insert,one,run,verify_schema

pytestmark=pytest.mark.skipif(os.getenv("RUN_MYSQL_TESTS")!="1",reason="Requires a disposable MySQL database with schema imported")

def test_real_schema_workflow(tmp_path):
    assert s.db_name.startswith("cv_mapping_test"),"Use a disposable test database."
    verify_schema()
    cfg=replace(s,secret="test-secret-"*5,worker=False,storage=tmp_path)
    email=f"test-{uuid.uuid4().hex}@example.com"; password="test-password-1234"
    with engine.begin() as c:
        insert(c,"INSERT INTO app_users(full_name,email,password_hash,role) VALUES('Synthetic Owner',:e,:p,'owner')",e=email,p=auth.hash_password(password))
    with patch.object(main,"s",cfg),patch.object(auth,"s",cfg),patch.object(documents,"s",cfg),patch.object(worker,"s",cfg):
        with TestClient(main.app) as client:
            assert client.post("/api/auth/login",json={"email":email,"password":password}).status_code==200
            p=client.post("/api/positions",json={"position_name":"Synthetic Engineer","fields":[{"field_key":"education","field_label":"Education"}],"criteria":[{"criterion_key":"skill","criterion_label":"Python","requirement_text":"Python"}]}).json()
            d=Document();d.add_paragraph("Name: Synthetic Candidate\nBSc in CSE. Python.");b=io.BytesIO();d.save(b)
            r=client.post("/api/batches",data={"position_version_ids":str([p["version_id"]]),"batch_name":"Synthetic batch","confirmed":"true","data_classification":"synthetic"},files=[("files",("test.docx",b.getvalue(),"application/vnd.openxmlformats-officedocument.wordprocessingml.document"))])
            assert r.status_code==201,r.text
            bid=r.json()["batch_id"]
            # Process the exact test job on the disposable DB; mocked external call.
            job=worker.claim();assert job["batch_id"]==bid
            response={"positions":[{"position_version_id":p["version_id"],"fields":[{"field_id":p["fields"][0]["id"],"value":"BSc in CSE","quote":"BSc in CSE"}],"criteria":[{"criterion_id":p["criteria"][0]["id"],"status":"documented","quote":"Python"}]}]}
            with patch.object(ai,"call",return_value=response):worker.process(job)
            result=client.get(f"/api/batches/{bid}/positions/{p['version_id']}/results").json()
            m=result["candidates"][0];assert m["values"][str(p["fields"][0]["id"])]["effective_value"]=="BSc in CSE"
            r=client.put(f"/api/mappings/{m['mapping_id']}/review",json={"row_version":m["row_version"],"review_status":"confirmed","values":[]})
            assert r.status_code==200,r.text
            excel=client.get(f"/api/batches/{bid}/export");assert excel.status_code==200
            assert load_workbook(io.BytesIO(excel.content)).active["D2"].value=="BSc in CSE"
