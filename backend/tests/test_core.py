import io
import json
from dataclasses import replace
from datetime import datetime,timedelta
from types import SimpleNamespace
from unittest.mock import patch,MagicMock
import httpx
import pytest
from docx import Document
from openpyxl import load_workbook
from app import ai,auth,documents
from app.worker import clean_analysis, cast_value
from app.batches import make_book,xcell
from app.schemas import PositionSpec
from app.main import app

def test_position_schema():
    p=PositionSpec(position_name="Engineer",fields=[{"field_key":"degree","field_label":"Degree"}])
    assert p.fields[0].field_key=="degree"
    with pytest.raises(ValueError):
        PositionSpec(position_name="Engineer",fields=[{"field_key":"x","field_label":"X"}]*2)

def test_document_and_hash(tmp_path):
    data=io.BytesIO();d=Document();d.add_paragraph("Name: Test Candidate\nPython engineer. BSc in Computer Science.");d.save(data)
    content=data.getvalue()
    with patch.object(documents,"s",replace(documents.s,storage=tmp_path)):
        a=documents.save_document(SimpleNamespace(filename="test.docx",file=io.BytesIO(content)))
        b=documents.save_document(SimpleNamespace(filename="different.docx",file=io.BytesIO(content)))
        assert a["sha"]==b["sha"] and a["key"]==b["key"]
        raw,_=documents.extract_text({"storage_key":a["key"]})
        assert "BSc" in raw
        assert documents.local_contacts(raw)["full_name"]=="Test Candidate"
        with pytest.raises(documents.DocumentError):documents.save_document(SimpleNamespace(filename="fake.pdf",file=io.BytesIO(b"bad")))
        with pytest.raises(documents.DocumentError):documents.safe_path("../escape")

def test_redaction():
    raw="Name: Test Candidate\n test@example.com\n+8801712345678\nPython"
    c=documents.local_contacts(raw)
    assert c["email"]=="test@example.com"
    redacted=documents.redact_contacts(raw,c)
    assert "test@example.com" not in redacted and "+8801712345678" not in redacted and "Test Candidate" not in redacted
    dated="Name: Test Candidate\nBSc in Engineering | 2022 - 2026\n+8801712345678"
    assert "2022 - 2026" in documents.redact_contacts(dated,documents.local_contacts(dated))

def spec():
    return [{"version_id":1,"fields":[{"id":5,"data_type":"text","profile_source_key":None,"is_contact_or_private":False},{"id":6,"data_type":"email","profile_source_key":"email","is_contact_or_private":True}],
             "criteria":[{"id":7}]}]

def test_evidence_and_local_field():
    r={"positions":[{"position_version_id":1,"fields":[{"field_id":5,"value":"BSc","quote":"BSc in CSE"}],"criteria":[{"criterion_id":7,"status":"documented","quote":"Python"}]}]}
    value=clean_analysis(r,spec(),"BSc in CSE. Python.",{"email":"test@example.com"})[0]
    assert value["suggestion"]=="suggested"
    assert value["fields"][1]["value"]=="test@example.com"
    r["positions"][0]["fields"][0]["quote"]="invented quote"
    r["positions"][0]["criteria"][0]["quote"]="not visible"
    value=clean_analysis(r,spec(),"BSc in CSE. Python.",{})[0]
    assert value["fields"][0]["value"] is None and value["suggestion"]=="unclear"
    with pytest.raises(ValueError):clean_analysis({"positions":[]},spec(),"",{})
    r["positions"][0]["fields"].append({"field_id":999,"value":"bad","quote":"Python"})
    with pytest.raises(ValueError):clean_analysis(r,spec(),"Python",{})

def test_casts():
    assert cast_value("5","integer")==5 and cast_value("true","boolean") is True
    assert cast_value('["Python","SQL"]',"list")==["Python","SQL"]
    assert cast_value("2025-01-01","date")=="2025-01-01"
    with pytest.raises(ValueError):cast_value("unknown","integer")
    with pytest.raises(ValueError):cast_value("NaN","decimal")
    with pytest.raises(ValueError):cast_value("1e10000","decimal")

def test_scheduler_eligible_key_and_reset():
    t=datetime(2026,12,17,12)
    creds=[{"id":1,"key_alias":"a","enabled":1,"health_status":"cooldown","cooldown_until":t+timedelta(seconds=20),"consecutive_failures":2,"average_latency_ms":5,"last_used_at":t},
           {"id":2,"key_alias":"b","enabled":1,"health_status":"healthy","cooldown_until":None,"consecutive_failures":0,"average_latency_ms":80,"last_used_at":t-timedelta(minutes=1)},
           {"id":3,"key_alias":"c","enabled":0,"health_status":"disabled","cooldown_until":None,"consecutive_failures":0,"average_latency_ms":1,"last_used_at":None}]
    assert ai.eligible_key(creds,{"a","b","c"},t)["id"]==2
    assert ai.eligible_key(creds,{"a"},t) is None
    a,b=ai.day_window(t)
    assert a<=t<b and b-a==timedelta(days=1)
    assert ai.retry_after("120")==120
    assert ai.retry_after(None)==60

def mock_response(code,body,headers=None):
    c=MagicMock(); c.__enter__.return_value=c
    c.post.return_value=httpx.Response(code,json=body,headers=headers or {})
    return c

def test_429_quota_and_503_recovery():
    for code,expected,quota in [(429,"QUOTA",True),(503,"UPSTREAM",False)]:
        c=mock_response(code,{"error":{"message":"temporary"}},{"Retry-After":"120"})
        with patch.object(ai,"reserve",return_value=(1,2,3,"key")),patch.object(ai,"finish") as f,patch.object(ai.httpx,"Client",return_value=c):
            with pytest.raises(ai.RetryJob) as exc:ai.call({"id":1},"text",[])
            assert exc.value.code==expected and exc.value.quota==quota
            assert f.called
            if quota:assert exc.value.delay>=120

def test_valid_ai_response():
    result={"positions":[]}
    c=mock_response(200,{"candidates":[{"finishReason":"STOP","content":{"parts":[{"text":json.dumps(result)}]}}]})
    with patch.object(ai,"reserve",return_value=(1,2,3,"key")),patch.object(ai,"finish") as f,patch.object(ai.httpx,"Client",return_value=c):
        assert ai.call({"id":1},"text",[])==result
        assert f.call_args.args[3]=="succeeded"

def test_excel_dynamic_columns_formula_safety():
    assert xcell("=1+1")=="'=1+1"
    r={"fields":[{"id":9,"field_label":"Name"},{"id":10,"field_label":"Skill"}],"candidates":[{"original_filename":"x.pdf","review_status":"confirmed","ai_suggestion":"suggested","values":{"9":{"effective_value":"Synthetic"},"10":{"effective_value":["Python","SQL"]}}}]}
    wb=load_workbook(make_book([("Senior Engineer",r)]))
    assert wb.active["D1"].value=="Name" and wb.active["D2"].value=="Synthetic"
    assert wb.active["E2"].value=='["Python", "SQL"]'

def test_auth():
    h=auth.hash_password("a-strong-password")
    assert auth.verify_password("a-strong-password",h)
    assert not auth.verify_password("wrong",h)
    with patch.object(auth,"s",replace(auth.s,secret="x"*48)):
        token=auth.token_for(42)
        assert auth.decode_token(token)==42 and auth.decode_token(token+"x") is None

def test_api_contract():
    p=app.openapi()["paths"]
    for x in ["/api/positions","/api/batches","/api/batches/{bid}/positions/{vid}/results","/api/batches/{bid}/documents/{did}/assessments","/api/mappings/{mid}/review","/api/batches/{bid}/export"]:
        assert x in p

def test_single_best_position_and_unmatched():
    from app.matching import evidence_counts,choose_position
    def a(mid,essential,optional,status="pending"):
        return {"mapping_id":mid,"review_status":status,**evidence_counts(
            [{"is_essential":True,"status":x} for x in essential]+
            [{"is_essential":False,"status":x} for x in optional])}
    weak=a(1,["documented"],["not_mentioned"])
    strong=a(2,["documented"],["documented"])
    irrelevant=a(3,["not_mentioned"],["documented"])
    assert choose_position([weak,strong,irrelevant])[0]==2
    assert choose_position([weak,irrelevant])[0]==1 # optional evidence is not mandatory
    assert choose_position([irrelevant])[0] is None
    assert choose_position([weak,a(4,["documented"],["not_mentioned"])])[0] is None # tie
    assert choose_position([a(5,[],[])])[0] is None # no criteria
    assert choose_position([a(6,["partially_documented"],["documented"])])[0] is None
    assert choose_position([dict(weak,review_status="confirmed"),strong])[0]==1
    assert choose_position([dict(weak,review_status="confirmed"),dict(strong,review_status="corrected")])[0] is None
    assert choose_position([dict(strong,review_status="not_selected")])[0] is None
    assert choose_position([dict(strong,review_status="not_selected"),weak])[0] is None

def test_worker_only_suggests_supported_best_position():
    specs=[{"version_id":i,"fields":[],"criteria":[{"id":i*10,"is_essential":True},{"id":i*10+1,"is_essential":False}]} for i in (1,2,3)]
    r={"positions":[{"position_version_id":i,"fields":[],"criteria":[
        {"criterion_id":i*10,"status":"documented" if i<3 else "not_mentioned","quote":"Python" if i<3 else ""},
        {"criterion_id":i*10+1,"status":"documented" if i==2 else "not_mentioned","quote":"FastAPI" if i==2 else ""}
    ]} for i in (1,2,3)]}
    cleaned=clean_analysis(r,specs,"Python and FastAPI",{})
    assert [a["version"] for a in cleaned if a["suggestion"]=="suggested"]==[2]
    for p in r["positions"]:
        for k in p["criteria"]:
            k["status"]="not_mentioned";k["quote"]=""
    assert not any(a["suggestion"]=="suggested" for a in clean_analysis(r,specs,"Python and FastAPI",{}))

def test_sql_helpers_accept_bind_names_matching_arguments():
    # Bind placeholders must never collide with the connection/query parameters.
    from sqlalchemy import create_engine
    from app.db import run, rows, one, insert
    engine_test = create_engine("sqlite:///:memory:")
    with engine_test.begin() as conn:
        run(conn, "CREATE TABLE sample (id INTEGER PRIMARY KEY, val TEXT)")
        ident = insert(conn, "INSERT INTO sample(val) VALUES (:c)", c="candidate")
        run(conn, "UPDATE sample SET val=:sql WHERE id=:c", sql="updated", c=ident)
        assert one(conn, "SELECT val FROM sample WHERE id=:c", c=ident) == {"val": "updated"}
        assert rows(conn, "SELECT :c AS c, :sql AS sql, :p AS p, :params AS params", c=1, sql=2, p=3, params=4) == [{"c": 1, "sql": 2, "p": 3, "params": 4}]
    engine_test.dispose()


def test_dynamic_contact_columns_are_local():
    from app.worker import prompt_specs
    specs=[{"version_id":10,"position_name":"Engineer","job_description":"","criteria":[],"fields":[
        {"id":1,"field_label":"Candidate Name","field_key":"custom_name","data_type":"text","profile_source_key":None,"is_contact_or_private":False},
        {"id":2,"field_label":"Email address","field_key":"field_2","data_type":"email","profile_source_key":None,"is_contact_or_private":False}
    ]}]
    assert prompt_specs(specs)[0]["fields"]==[]
    result=clean_analysis({"positions":[{"position_version_id":10,"fields":[],"criteria":[]}]},specs,"CV",{"full_name":"Synthetic Test","email":"example@example.com"})
    assert [f["value"] for f in result[0]["fields"]]==["Synthetic Test","example@example.com"]


def test_large_catalog_partitions_without_omission_and_strict_response():
    from app.worker import request_groups
    specs=[{"version_id":i,"position_name":"Engineer "+str(i),"job_description":"","fields":[],
        "criteria":[{"id":1000*i+j,"requirement_text":"Skill "+str(j),"is_essential":True} for j in range(30)]}
        for i in range(1,106)]
    groups=list(request_groups("A synthetic CV.",specs,"criteria",24))
    assert all(sum(len(p["criteria"]) for p in group)<=24 for group in groups)
    assert all(len({p["version_id"] for p in group})==len(group) for group in groups)
    assert sorted(k["id"] for group in groups for p in group for k in p["criteria"])==sorted(k["id"] for p in specs for k in p["criteria"])
    with pytest.raises(ValueError,match="Incomplete"):
        clean_analysis({"positions":[{"position_version_id":1,"fields":[],"criteria":[]}]},specs[:1],"CV",{})
