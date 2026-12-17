import json
import uuid
import io
import re
from fastapi import APIRouter, Depends, File, Form, UploadFile, HTTPException, Query
from fastapi.responses import StreamingResponse, FileResponse
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment
from openpyxl.utils import get_column_letter
from .auth import current_user, owner, editor
from .config import settings as s
from .db import engine, rows, one, run, insert, dump, load
from .documents import save_document, safe_path, DocumentError
from .schemas import Review
from .worker import cast_value

router=APIRouter(prefix="/api",tags=["mapping"])

@router.post("/batches",status_code=201)
def create_batch(files:list[UploadFile]=File(...),position_version_ids:str=Form(...),
                 batch_name:str=Form("CV upload"),data_classification:str=Form("real_candidate"),
                 confirmed:bool=Form(False),user=Depends(owner)):
    if not 1<=len(files)<=s.max_files: raise HTTPException(400,f"Upload 1 to {s.max_files} CVs.")
    if not batch_name.strip() or len(batch_name)>200: raise HTTPException(400,"Enter a valid batch name.")
    if data_classification not in {"synthetic","anonymized","real_candidate"} or not confirmed:
        raise HTTPException(400,"Confirm data classification and authorization.")
    if data_classification=="real_candidate" and not s.real_allowed:
        raise HTTPException(400,"Real CV data requires an approved paid Gemini service. Use synthetic/anonymized non-confidential test CVs in free mode.")
    try:
        versions=json.loads(position_version_ids)
        if not isinstance(versions,list) or not 1<=len(versions)<=30 or any(type(v) is not int or v<=0 for v in versions) or len(set(versions))!=len(versions):raise ValueError()
    except (ValueError,TypeError): raise HTTPException(400,"Choose valid positions.")
    selected=[]
    with engine.connect() as c:
        for vid in versions:
            p=one(c,"""SELECT pv.id,pv.position_id FROM position_versions pv JOIN positions p ON p.id=pv.position_id
              WHERE pv.id=:v AND pv.version_status='published' AND p.position_status='active'""",v=vid)
            if not p:raise HTTPException(409,"Position version changed. Reload positions.")
            selected.append(p)
    saved=[]; bad=[]; seen=set()
    for f in files:
        try:
            d=save_document(f)
            if d["sha"] in seen:raise DocumentError("Duplicate document in this batch.")
            seen.add(d["sha"]); saved.append(d)
        except DocumentError as e:bad.append({"filename":f.filename,"reason":str(e)})
    if not saved:raise HTTPException(400,{"message":"No valid documents.","rejected":bad})
    with engine.begin() as c:
        # Freeze version choices; check again to avoid stale upload selection.
        for p in selected:
            if not one(c,"""SELECT pv.id FROM position_versions pv JOIN positions pos ON pos.id=pv.position_id
                WHERE pv.id=:v AND pv.version_status='published' AND pos.position_status='active' FOR UPDATE""",v=p["id"]):
                raise HTTPException(409,"A position changed during upload; refresh and retry.")
        bid=insert(c,"INSERT INTO batches(batch_ref,batch_name,created_by,batch_status) VALUES(:ref,:n,:u,'queued')",
                   ref=str(uuid.uuid4()),n=batch_name.strip(),u=user["id"])
        for p in selected:
            run(c,"INSERT INTO batch_positions(batch_id,position_id,position_version_id) VALUES(:b,:p,:v)",b=bid,p=p["position_id"],v=p["id"])
        count=0
        for d in saved:
            # Unique hash also protects concurrent uploads. Preserve original classification.
            # Use a bound non-reserved parameter name.
            run(c,"""INSERT INTO cv_documents(uploaded_by,original_filename,storage_key,mime_type,file_size_bytes,
               sha256_hex,data_classification) VALUES(:u,:n,:k,:mime,:size,:sha,:classification)
               ON DUPLICATE KEY UPDATE id=id""",u=user["id"],n=d["name"],k=d["key"],mime=d["mime"],size=d["size"],sha=d["sha"],classification=data_classification)
            existing=one(c,"SELECT id,data_classification,document_status FROM cv_documents WHERE sha256_hex=:sha FOR UPDATE",sha=d["sha"])
            if existing["data_classification"]!=data_classification or existing["document_status"]=="archived":
                bad.append({"filename":d["name"],"reason":"Existing document classification differs or document is archived."});continue
            run(c,"INSERT INTO batch_documents(batch_id,document_id,upload_filename) VALUES(:b,:d,:n)",b=bid,d=existing["id"],n=d["name"])
            run(c,"INSERT INTO cv_jobs(batch_id,document_id,max_attempts) VALUES(:b,:d,:a)",b=bid,d=existing["id"],a=s.attempts)
            count+=1
        if not count:raise HTTPException(400,{"message":"No accepted files.","rejected":bad})
    return {"batch_id":bid,"accepted":count,"rejected":bad}

@router.get("/batches")
def list_batches(_=Depends(current_user)):
    with engine.connect() as c:
        return rows(c,"SELECT * FROM v_batch_progress ORDER BY batch_id DESC LIMIT 200")

@router.get("/batches/{bid}")
def batch_detail(bid:int,_=Depends(current_user)):
    with engine.connect() as c:
        b=one(c,"SELECT * FROM v_batch_progress WHERE batch_id=:b",b=bid)
        if not b:raise HTTPException(404,"Batch not found.")
        b["positions"]=rows(c,"""SELECT p.position_version_id AS version_id,pv.position_name_snapshot AS position_name
             FROM batch_positions p JOIN position_versions pv ON pv.id=p.position_version_id WHERE p.batch_id=:b""",b=bid)
        b["documents"]=rows(c,"""SELECT v.*,j.attempt_count,j.max_attempts,j.next_attempt_at
             FROM v_batch_document_review v LEFT JOIN cv_jobs j ON j.id=v.job_id WHERE v.batch_id=:b ORDER BY v.document_id""",b=bid)
        return b

@router.post("/batches/{bid}/retry")
def retry_batch(bid:int,user=Depends(owner)):
    with engine.begin() as c:
        if not one(c,"SELECT id FROM batches WHERE id=:b FOR UPDATE",b=bid):raise HTTPException(404,"Batch not found.")
        n=run(c,"""UPDATE cv_jobs SET job_status='queued',attempt_count=0,next_attempt_at=UTC_TIMESTAMP(6),
                lease_token=NULL,lease_worker_id=NULL,lease_expires_at=NULL,finished_at=NULL,last_error_code=NULL,last_error_summary=NULL
                WHERE batch_id=:b AND job_status='failed'""",b=bid).rowcount
        if n:run(c,"UPDATE batches SET batch_status='queued',finished_at=NULL WHERE id=:b",b=bid)
        return {"requeued":n}

def position_results(c,bid,vid):
    fields=rows(c,"SELECT id,field_key,field_label,data_type,display_order FROM position_fields WHERE position_version_id=:v ORDER BY display_order,id",v=vid)
    criteria=rows(c,"SELECT id,criterion_label,requirement_text FROM position_criteria WHERE position_version_id=:v ORDER BY display_order,id",v=vid)
    candidates=rows(c,"""SELECT m.*,cc.full_name AS candidate_name,cm.review_notes FROM v_position_mapping_results m
          JOIN candidate_mappings cm ON cm.id=m.mapping_id
          LEFT JOIN candidate_contacts cc ON cc.candidate_id=m.candidate_id
          WHERE m.batch_id=:b AND m.position_version_id=:v ORDER BY m.document_id""",b=bid,v=vid)
    byid={x["mapping_id"]:x for x in candidates}
    for x in candidates:x["values"]={};x["criteria"]=[]
    for r in rows(c,"SELECT f.*,mv.ai_value AS original_ai_value FROM v_position_field_values f LEFT JOIN mapping_values mv ON mv.mapping_id=f.mapping_id AND mv.field_id=f.field_id WHERE f.batch_id=:b AND f.position_version_id=:v",b=bid,v=vid):
        r["effective_value"]=load(r["effective_value"]);r["original_ai_value"]=load(r["original_ai_value"]);r["evidence_json"]=load(r["evidence_json"])
        if r["mapping_id"] in byid:byid[r["mapping_id"]]["values"][str(r["field_id"])]=r
    for r in rows(c,"SELECT * FROM v_position_criterion_evidence WHERE batch_id=:b AND position_version_id=:v ORDER BY display_order,criterion_id",b=bid,v=vid):
        r["evidence_json"]=load(r["evidence_json"])
        if r["mapping_id"] in byid:byid[r["mapping_id"]]["criteria"].append(r)
    return {"fields":fields,"criteria":criteria,"candidates":candidates}

@router.get("/batches/{bid}/positions/{vid}/results")
def results(bid:int,vid:int,_=Depends(current_user)):
    with engine.connect() as c:
        if not one(c,"SELECT batch_id FROM batch_positions WHERE batch_id=:b AND position_version_id=:v",b=bid,v=vid):
            raise HTTPException(404,"Position not in batch.")
        return position_results(c,bid,vid)

@router.put("/mappings/{mid}/review")
def review(mid:int,spec:Review,user=Depends(editor)):
    with engine.begin() as c:
        m=one(c,"SELECT * FROM candidate_mappings WHERE id=:id FOR UPDATE",id=mid)
        if not m:raise HTTPException(404,"Mapping not found.")
        if m["row_version"]!=spec.row_version:raise HTTPException(409,"Result changed. Refresh before reviewing.")
        seen=set()
        for val in spec.values:
            if val.field_id in seen:raise HTTPException(400,"Duplicate field override.")
            seen.add(val.field_id)
            f=one(c,"SELECT data_type FROM position_fields WHERE id=:f AND position_version_id=:v",f=val.field_id,v=m["position_version_id"])
            if not f:raise HTTPException(400,"Field does not belong to the position.")
            try:value=cast_value(val.value,f["data_type"]) if val.active else None
            except Exception:raise HTTPException(422,"Invalid field value for "+f["data_type"]) from None
            run(c,"""INSERT INTO mapping_values(mapping_id,position_version_id,field_id,owner_override_active,owner_value,edited_by,edited_at)
                  VALUES(:m,:v,:f,:active,:value,:u,UTC_TIMESTAMP(6))
                  ON DUPLICATE KEY UPDATE owner_override_active=:active,owner_value=:value,edited_by=:u,edited_at=UTC_TIMESTAMP(6)""",
                  m=mid,v=m["position_version_id"],f=val.field_id,active=val.active,value=dump(value),u=user["id"])
        run(c,"""UPDATE candidate_mappings SET review_status=:s,review_notes=:n,reviewed_by=:u,reviewed_at=UTC_TIMESTAMP(6),
             row_version=row_version+1 WHERE id=:m""",s=spec.review_status,n=spec.review_notes,u=user["id"],m=mid)
        run(c,"INSERT INTO audit_logs(actor_user_id,action_type,entity_type,entity_id,safe_metadata) VALUES(:u,'review_mapping','mapping',:m,:meta)",
            u=user["id"],m=mid,meta=dump({"review_status":spec.review_status,"overridden_fields":len(spec.values)}))
    return {"ok":True}

@router.get("/documents/{did}/file")
def download_cv(did:int,_=Depends(current_user)):
    with engine.connect() as c:doc=one(c,"SELECT storage_key,original_filename,mime_type FROM cv_documents WHERE id=:d",d=did)
    if not doc:raise HTTPException(404,"Document not found.")
    path=safe_path(doc["storage_key"])
    if not path.is_file():raise HTTPException(404,"File unavailable.")
    return FileResponse(path,media_type=doc["mime_type"],filename=doc["original_filename"],headers={"Cache-Control":"no-store"})

def xcell(v):
    if v is None:return ""
    if isinstance(v,(dict,list)):v=json.dumps(v,ensure_ascii=False)
    if isinstance(v,str):
        v=re.sub(r"[\x00-\x08\x0B\x0C\x0E-\x1F]","",v)[:32760]
        # Prevent spreadsheet formula injection.
        if v.lstrip().startswith(("=","+","-","@")) or v.startswith(("\t","\r","\n")):v="'"+v
    return v

def make_book(position_data,unmapped=None):
    wb=Workbook(); wb.remove(wb.active)
    for name,result in position_data:
        label=re.sub(r"[:\\/?*\[\]]","-",name)[:27] or "Position"
        sheet=wb.create_sheet(label)
        fields=result["fields"]
        sheet.append(["CV file","Review","AI evidence status"]+[xcell(f["field_label"]) for f in fields])
        for m in result["candidates"]:
            sheet.append([xcell(m["original_filename"]),m["review_status"],m["ai_suggestion"]]+[
                xcell(m["values"].get(str(f["id"]),{}).get("effective_value")) for f in fields])
    if unmapped is not None:
        sheet=wb.create_sheet("All uploaded CVs")
        sheet.append(["CV file","Processing status","Mappings","Pending review"])
        for d in unmapped:sheet.append([xcell(d["upload_filename"]),d["job_status"] or "not queued",d["mapping_count"],d["pending_review_count"]])
    if not wb.worksheets:wb.create_sheet("Results").append(["No reviewed results"])
    for sheet in wb:
        sheet.freeze_panes="A2";sheet.auto_filter.ref=sheet.dimensions
        for cell in sheet[1]:cell.fill=PatternFill("solid",fgColor="19394A");cell.font=Font(color="FFFFFF",bold=True);cell.alignment=Alignment(wrap_text=True)
        for i,col in enumerate(sheet.columns,1):
            sheet.column_dimensions[get_column_letter(i)].width=min(45,max(15,max(len(str(cell.value or "")) for cell in col)+2))
    data=io.BytesIO();wb.save(data);data.seek(0);return data

@router.get("/batches/{bid}/export")
def export(bid:int,position_version_id:int|None=None,include_pending:bool=False,user=Depends(current_user)):
    with engine.begin() as c:
        if not one(c,"SELECT id FROM batches WHERE id=:b",b=bid):raise HTTPException(404,"Batch not found.")
        ps=rows(c,"""SELECT bp.position_version_id AS vid,pv.position_name_snapshot AS name FROM batch_positions bp
          JOIN position_versions pv ON pv.id=bp.position_version_id WHERE bp.batch_id=:b ORDER BY bp.position_version_id""",b=bid)
        if position_version_id is not None:ps=[p for p in ps if p["vid"]==position_version_id]
        if not ps:raise HTTPException(404,"Position not in batch.")
        data=[];count=0
        for p in ps:
            r=position_results(c,bid,p["vid"])
            if not include_pending:r["candidates"]=[m for m in r["candidates"] if m["review_status"] in {"confirmed","corrected","not_selected"}]
            count+=len(r["candidates"]);data.append((p["name"],r))
        unmapped=rows(c,"SELECT * FROM v_batch_document_review WHERE batch_id=:b ORDER BY document_id",b=bid) if include_pending and position_version_id is None else None
        book=make_book(data,unmapped)
        fname=f"CV_mapping_batch_{bid}.xlsx"
        run(c,"""INSERT INTO exports(batch_id,position_version_id,requested_by,export_scope,review_filter,export_status,file_name,total_rows,completed_at)
             VALUES(:b,:v,:u,:scope,:filter,'completed',:name,:n,UTC_TIMESTAMP(6))""",b=bid,v=position_version_id,u=user["id"],
             scope="single_position" if position_version_id else "all_positions",filter="all_with_status" if include_pending else "reviewed_only",name=fname,n=count)
    return StreamingResponse(book,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                             headers={"Content-Disposition":f'attachment; filename="{fname}"',"Cache-Control":"no-store"})
