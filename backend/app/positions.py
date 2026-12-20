from uuid import uuid4
from fastapi import APIRouter, Depends, HTTPException
from .auth import current_user, owner
from .db import engine, rows, one, run, insert
from .schemas import PositionSpec
from .documents import contact_source

router=APIRouter(prefix="/api/positions",tags=["positions"])

def detail(c, version_id):
    position=one(c,"""SELECT pv.id AS version_id,pv.position_id,pv.position_name_snapshot AS position_name,
        p.department,p.position_code,p.position_status,pv.version_number,pv.job_description
        FROM position_versions pv JOIN positions p ON p.id=pv.position_id WHERE pv.id=:v""",v=version_id)
    if not position: return None
    position["fields"]=rows(c,"SELECT * FROM position_fields WHERE position_version_id=:v ORDER BY display_order,id",v=version_id)
    position["criteria"]=rows(c,"SELECT * FROM position_criteria WHERE position_version_id=:v ORDER BY display_order,id",v=version_id)
    return position

def write_version(c, pid, spec, user_id):
    old=one(c,"SELECT COALESCE(MAX(version_number),0) AS n FROM position_versions WHERE position_id=:p",p=pid)
    run(c,"UPDATE position_versions SET version_status='superseded' WHERE position_id=:p AND version_status='published'",p=pid)
    v=insert(c,"""INSERT INTO position_versions(position_id,version_number,position_name_snapshot,job_description,
       version_status,created_by,published_at) VALUES(:p,:n,:name,:jd,'published',:u,UTC_TIMESTAMP(6))""",
       p=pid,n=old["n"]+1,name=spec.position_name,jd=spec.job_description,u=user_id)
    for order,f in enumerate(spec.fields):
        run(c,"""INSERT INTO position_fields(position_version_id,field_key,field_label,data_type,extraction_instruction,
           profile_source_key,is_required,is_contact_or_private,display_order)
           VALUES(:v,:k,:l,:t,:i,:src,:r,:private,:o)""",v=v,k=f.field_key,l=f.field_label,t=f.data_type,
           i=f.extraction_instruction,src=contact_source(f.model_dump()),r=f.is_required,private=f.is_contact_or_private or contact_source(f.model_dump()) is not None,o=order)
    for order,k in enumerate(spec.criteria):
        run(c,"""INSERT INTO position_criteria(position_version_id,criterion_key,criterion_label,requirement_text,requirement_type,is_essential,display_order)
           VALUES(:v,:k,:l,:r,:t,:e,:o)""",v=v,k=k.criterion_key,l=k.criterion_label,r=k.requirement_text,t=k.requirement_type,e=k.is_essential,o=order)
    return v

@router.get("")
def list_positions(_=Depends(current_user)):
    with engine.connect() as c:
        return rows(c,"""SELECT p.id,p.position_name,p.position_code,p.department,p.position_status,pv.id AS version_id,
          pv.version_number,(SELECT COUNT(*) FROM position_fields f WHERE f.position_version_id=pv.id) AS field_count,
          (SELECT COUNT(*) FROM position_criteria k WHERE k.position_version_id=pv.id) AS criterion_count
          FROM positions p JOIN position_versions pv ON pv.position_id=p.id AND pv.version_status='published'
          ORDER BY p.position_status,p.position_name""")

@router.get("/versions/{version_id}")
def get_version(version_id:int,_=Depends(current_user)):
    with engine.connect() as c:
        v=detail(c,version_id)
    if not v: raise HTTPException(404,"Position not found.")
    return v

@router.post("",status_code=201)
def create_position(spec:PositionSpec,user=Depends(owner)):
    if not spec.criteria:raise HTTPException(422,"Add at least one matching criterion.")
    with engine.begin() as c:
        pid=insert(c,"INSERT INTO positions(position_code,position_name,department,created_by) VALUES(:code,:n,:d,:u)",
                   code="POS-"+uuid4().hex[:12].upper(),n=spec.position_name,d=spec.department,u=user["id"])
        v=write_version(c,pid,spec,user["id"])
        return detail(c,v)

@router.put("/{pid}")
def update_position(pid:int,spec:PositionSpec,user=Depends(owner)):
    if not spec.criteria:raise HTTPException(422,"Add at least one matching criterion.")
    with engine.begin() as c:
        p=one(c,"SELECT id FROM positions WHERE id=:p FOR UPDATE",p=pid)
        if not p: raise HTTPException(404,"Position not found.")
        run(c,"UPDATE positions SET position_name=:n,department=:d WHERE id=:p",n=spec.position_name,d=spec.department,p=pid)
        v=write_version(c,pid,spec,user["id"])
        return detail(c,v)

@router.patch("/{pid}/archive")
def archive_position(pid:int,user=Depends(owner)):
    with engine.begin() as c:
        if not one(c,"SELECT id FROM positions WHERE id=:p",p=pid): raise HTTPException(404,"Position not found.")
        run(c,"UPDATE positions SET position_status='archived' WHERE id=:p",p=pid)
    return {"ok":True}
