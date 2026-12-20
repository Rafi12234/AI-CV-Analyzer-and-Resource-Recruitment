import logging
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, HTTPException, Response, Request, Depends
from fastapi.responses import JSONResponse, FileResponse
from .config import settings as s, ROOT
from .db import engine, verify_schema, one, rows
from .auth import COOKIE, TTL, current_user, token_for, verify_password
from .schemas import Login
from .positions import router as positions
from .batches import router as batches
from .worker import worker_loop
from .exams import router as exams, public as exam_access, expiry_loop

logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(name)s %(message)s")

@asynccontextmanager
async def lifespan(app):
    if len(s.secret)<32:
        raise RuntimeError("Run python -m app.setup_local first (APP_SECRET is missing).")
    verify_schema()
    stop=threading.Event()
    worker=None
    if s.worker:
        worker=threading.Thread(target=worker_loop,args=(stop,),daemon=True,name="cv-worker")
        worker.start()
    exam_thread=None
    if s.exam_worker:
        exam_thread=threading.Thread(target=expiry_loop,args=(stop,),daemon=True,name="exam-expiry")
        exam_thread.start()
    yield
    stop.set()
    if worker:worker.join(timeout=5)
    if exam_thread:exam_thread.join(timeout=5)
    engine.dispose()

app=FastAPI(title="CV Mapping API",version="1.0.0",lifespan=lifespan)
app.include_router(positions);app.include_router(batches);app.include_router(exams);app.include_router(exam_access)

@app.middleware("http")
async def security(request:Request,call_next):
    if request.url.path.startswith("/api/") and request.method not in {"GET","HEAD","OPTIONS"}:
        origin=request.headers.get("origin")
        if origin and origin not in s.origins:
            return JSONResponse({"detail":"Origin not allowed."},status_code=403)
    response=await call_next(request)
    if request.url.path.startswith("/api/"):response.headers["Cache-Control"]="no-store"
    response.headers["X-Content-Type-Options"]="nosniff"
    response.headers["X-Frame-Options"]="DENY"
    response.headers["Referrer-Policy"]="no-referrer"
    response.headers["Permissions-Policy"]="camera=(self), microphone=(self)"
    return response

@app.get("/api/health")
def health():
    with engine.connect() as c:one(c,"SELECT 1 AS ok")
    return {"status":"ok"}

failures={}
login_lock=threading.Lock()
@app.post("/api/auth/login")
def login(credentials:Login,response:Response,request:Request):
    ip=request.client.host if request.client else "local"
    key=(ip,credentials.email.lower())
    with login_lock:
        t=time.monotonic()
        for old in list(failures):
            if t-failures[old][0]>900:failures.pop(old,None)
        if failures.get(key,(0,0))[1]>=8:
            raise HTTPException(429,"Too many login attempts. Wait 15 minutes.")
    with engine.connect() as c:
        u=one(c,"SELECT id,full_name,email,role,password_hash FROM app_users WHERE email=:e AND is_active=1",e=credentials.email.lower().strip())
    if not u or not verify_password(credentials.password,u["password_hash"]):
        with login_lock:
            first,count=failures.get(key,(t,0)); failures[key]=(first,count+1)
        raise HTTPException(401,"Invalid email or password.")
    with login_lock:failures.pop(key,None)
    response.set_cookie(COOKIE,token_for(u["id"]),max_age=TTL,httponly=True,samesite="strict",secure=s.cookie_secure,path="/")
    u.pop("password_hash");return u

@app.post("/api/auth/logout")
def logout(response:Response):
    response.delete_cookie(COOKIE,path="/");return {"ok":True}

@app.get("/api/auth/me")
def me(user=Depends(current_user)):return user

@app.get("/api/settings")
def settings_info(_=Depends(current_user)):
    with engine.connect() as c:
        states=rows(c,"""SELECT health_status,COUNT(*) AS count FROM ai_api_credentials GROUP BY health_status""")
    return {"configured_keys":len(s.keys),"model":s.model,"tier":s.tier,"real_allowed":s.real_allowed,
            "max_files":s.max_files,"max_mb":s.max_mb,"rpm":s.rpm,"rpd":s.rpd,"credential_states":states}

# Optional single-origin production serving after npm run build.
dist=(ROOT.parent/"frontend"/"dist").resolve()
@app.get("/{path:path}",include_in_schema=False)
def frontend(path:str):
    if path.startswith("api/"):raise HTTPException(404,"API route not found.")
    target=(dist/path).resolve()
    if target.is_relative_to(dist) and target.is_file():return FileResponse(target)
    if (dist/"index.html").is_file():return FileResponse(dist/"index.html")
    raise HTTPException(404,"Frontend not built; run npm run dev in frontend.")
