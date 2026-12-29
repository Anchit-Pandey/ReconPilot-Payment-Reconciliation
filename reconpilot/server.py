"""FastAPI entry point. SQLite audit state, no real payment provider integration."""
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from typing import Literal
import hashlib

from fastapi import FastAPI, Form, File, UploadFile, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .engine import SCHEMA, Policy, read_csv, reconcile
from .demo import AS_OF, load_demo
from .agent import configuration, investigate

ROOT = Path(__file__).resolve().parents[1]
DB = Path(os.getenv("RECONPILOT_DB", str(ROOT/"data"/"reconpilot.sqlite3")))
PUBLIC_DEMO = os.getenv("RECONPILOT_PUBLIC_DEMO","0") == "1"
def demo_mode():
    return PUBLIC_DEMO
app = FastAPI(title="ReconPilot", version="1.1.0",
              docs_url=None if PUBLIC_DEMO else "/docs",
              redoc_url=None if PUBLIC_DEMO else "/redoc",
              openapi_url=None if PUBLIC_DEMO else "/openapi.json")
app.mount("/static",StaticFiles(directory=ROOT/"web"),name="static")

@contextmanager
def conn():
    DB.parent.mkdir(parents=True,exist_ok=True)
    c=sqlite3.connect(str(DB),timeout=10)
    c.row_factory=sqlite3.Row
    c.execute("PRAGMA foreign_keys=ON")
    try:
        with c:
            c.execute("""CREATE TABLE IF NOT EXISTS runs(
                  id TEXT PRIMARY KEY, created TEXT NOT NULL, synthetic INTEGER NOT NULL, payload TEXT NOT NULL)""")
            c.execute("""CREATE TABLE IF NOT EXISTS cases(
                  run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE, case_id TEXT NOT NULL,
                  status TEXT NOT NULL DEFAULT 'OPEN', proposal TEXT, review_note TEXT, version INTEGER NOT NULL DEFAULT 0,
                  PRIMARY KEY(run_id,case_id))""")
            c.execute("""CREATE TABLE IF NOT EXISTS audit(
                  seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
                  case_id TEXT NOT NULL, at TEXT NOT NULL, event TEXT NOT NULL, detail TEXT NOT NULL)""")
            yield c
    finally:
        c.close()

def now(): return datetime.now(timezone.utc).isoformat()

def context(c,run_id):
    row=c.execute("SELECT * FROM runs WHERE id=?",(run_id,)).fetchone()
    if row and demo_mode() and datetime.fromisoformat(row["created"]) < datetime.now(timezone.utc)-timedelta(hours=2):
        raise HTTPException(404,"Demo run expired. Load a new synthetic demo.")
    if not row: raise HTTPException(404,"Run not found")
    return row,json.loads(row["payload"])

def case(c,run_id,case_id):
    if demo_mode(): context(c,run_id)
    row=c.execute("SELECT * FROM cases WHERE run_id=? AND case_id=?",(run_id,case_id)).fetchone()
    if not row: raise HTTPException(404,"Exception not found")
    return row

def event(c,run_id,case_id,event,detail):
    if demo_mode() and c.execute("SELECT count(*) FROM audit WHERE run_id=?",(run_id,)).fetchone()[0]>=160:
        raise HTTPException(429,"Demo review limit reached; start a fresh synthetic run.")
    c.execute("INSERT INTO audit(run_id,case_id,at,event,detail) VALUES(?,?,?,?,?)",
              (run_id,case_id,now(),event,detail))

def snapshot(run_id):
    with conn() as c:
        c.execute("BEGIN")
        row,payload=context(c,run_id)
        states={s["case_id"]:dict(s) for s in c.execute("SELECT * FROM cases WHERE run_id=?",(run_id,))}
        for f in payload["findings"]:
            s=states[f["id"]]
            f.update(status=s["status"], version=s["version"],
                     proposal=json.loads(s["proposal"]) if s["proposal"] else None,
                     review_note=s["review_note"])
        audit=[dict(a) for a in c.execute("SELECT at,event,case_id,detail FROM audit WHERE run_id=? ORDER BY seq DESC",(run_id,))]
        return {"run_id":run_id,"created":row["created"],"synthetic":bool(row["synthetic"]),
                **payload,"audit":audit}

def save_run(data, policy, as_of, synthetic):
    try: report=reconcile(data,policy,as_of)
    except ValueError as e: raise HTTPException(400,str(e)) from None
    run_id=secrets.token_urlsafe(24)
    # Store only report evidence, not full upload files; sample available separately.
    report["dataset_digest"]=hashlib.sha256(json.dumps(data,sort_keys=True).encode()).hexdigest()
    with conn() as c:
        if demo_mode():
            c.execute("BEGIN IMMEDIATE")
            cutoff=(datetime.now(timezone.utc)-timedelta(hours=2)).isoformat()
            c.execute("DELETE FROM runs WHERE created<?",(cutoff,))
            if c.execute("SELECT count(*) FROM runs").fetchone()[0]>=100:
                raise HTTPException(429,"Demo temporarily busy. Try again later.")
        c.execute("INSERT INTO runs VALUES(?,?,?,?)",(run_id,now(),int(synthetic),json.dumps(report)))
        c.executemany("INSERT INTO cases(run_id,case_id) VALUES(?,?)",[(run_id,f["id"]) for f in report["findings"]])
        event(c,run_id,"","RECONCILED",f"{len(report['findings'])} exceptions detected")
    return snapshot(run_id)

@app.get("/",include_in_schema=False)
def home(): return FileResponse(ROOT/"web"/"index.html")

@app.get("/api/config")
def config():
    enabled,model=configuration()
    return {"gemini_configured":enabled and not demo_mode(),"model":model,"synthetic_only_ai":True,"public_demo":demo_mode()}

@app.get("/health")
def health(): return {"status":"ok","public_demo":demo_mode()}

@app.get("/api/sample/{kind}")
def sample(kind: str):
    if kind not in SCHEMA: raise HTTPException(404,"Unknown dataset")
    return FileResponse(ROOT/"sample"/(kind+".csv"),media_type="text/csv",filename=kind+".csv")

@app.post("/api/demo")
def demo():
    return save_run(load_demo(ROOT/"sample"),Policy(),AS_OF,True)

async def read_bounded(file):
    out=await file.read(2_000_001)
    if len(out)>2_000_000: raise HTTPException(413,"Each CSV must be at most 2 MB")
    return out

@app.post("/api/reconcile")
async def upload(orders: UploadFile=File(...),payments: UploadFile=File(...),
                 refunds: UploadFile=File(...),settlements: UploadFile=File(...),
                 as_of:str=Form(...),fee_bps:int=Form(200),settlement_hours:int=Form(48),
                 refund_hours:int=Form(72),tolerance_paise:int=Form(1)):
    files={"orders":orders,"payments":payments,"refunds":refunds,"settlements":settlements}
    try:
        data={k:read_csv(k,await read_bounded(f)) for k,f in files.items()}
        return save_run(data,Policy(fee_bps,settlement_hours,refund_hours,tolerance_paise),as_of,False)
    except ValueError as e: raise HTTPException(400,str(e)) from None
    finally:
        for f in files.values(): await f.close()

@app.get("/api/runs/{run_id}")
def get_run(run_id:str): return snapshot(run_id)

class InvestigationRequest(BaseModel):
    use_ai:bool=False
    expected_version:int=Field(ge=0)

@app.post("/api/runs/{run_id}/cases/{case_id}/investigate")
def run_investigation(run_id:str,case_id:str,body:InvestigationRequest):
    with conn() as c:
        run,payload=context(c,run_id)
        state=case(c,run_id,case_id)
        if state["version"]!=body.expected_version or state["status"] not in {"OPEN","PROPOSED","REJECTED"}:
            raise HTTPException(409,"Case changed or was already approved. Refresh.")
    finding=next((f for f in payload["findings"] if f["id"]==case_id),None)
    if finding is None: raise HTTPException(404,"Case not found")
    plan=investigate(finding,payload["policy"],use_ai=body.use_ai and not demo_mode(),synthetic=bool(run["synthetic"]))
    with conn() as c:
        # Optimistic concurrency prevents a slower model response overwriting a reviewed case.
        update=c.execute("""UPDATE cases SET status='PROPOSED',proposal=?,review_note=NULL,version=version+1
                     WHERE run_id=? AND case_id=? AND version=? AND status IN ('OPEN','PROPOSED','REJECTED')""",
                     (json.dumps(plan),run_id,case_id,body.expected_version))
        if update.rowcount!=1: raise HTTPException(409,"Case changed during investigation. Refresh.")
        event(c,run_id,case_id,"PROPOSED",plan["mode"]+": "+plan["next_action"])
    return snapshot(run_id)

class Review(BaseModel):
    decision:Literal["APPROVED","REJECTED"]
    note:str=Field(min_length=3,max_length=500)
    expected_version:int=Field(ge=0)

@app.post("/api/runs/{run_id}/cases/{case_id}/review")
def review(run_id:str,case_id:str,body:Review):
    if len(body.note.strip())<3: raise HTTPException(400,"Add a short review rationale")
    with conn() as c:
        state=case(c,run_id,case_id)
        updated=c.execute("""UPDATE cases SET status=?,review_note=?,version=version+1
                    WHERE run_id=? AND case_id=? AND status='PROPOSED' AND version=?""",
                    (body.decision,body.note.strip(),run_id,case_id,body.expected_version))
        if updated.rowcount!=1: raise HTTPException(409,"Only the current proposal may be reviewed")
        event(c,run_id,case_id,body.decision,"Local review only: "+body.note.strip())
    return snapshot(run_id)

@app.get("/api/runs/{run_id}/export")
def export(run_id:str):
    return JSONResponse(snapshot(run_id),headers={"Content-Disposition":"attachment; filename=reconciliation-report.json",
                                                 "Cache-Control":"no-store"})

@app.delete("/api/runs/{run_id}")
def delete_run(run_id:str):
    with conn() as c:
        deleted=c.execute("DELETE FROM runs WHERE id=?",(run_id,))
        if deleted.rowcount!=1: raise HTTPException(404,"Run not found")
    return {"deleted":True}

@app.middleware("http")
async def prevent_cache(request, call_next):
    if demo_mode() and request.url.path=="/api/reconcile":
        return JSONResponse({"detail":"Uploads disabled on the public synthetic demo. Use local mode to upload files."},status_code=403)
    if demo_mode() and request.method in {"POST","DELETE"}:
        origin=request.headers.get("origin")
        if origin:
            from urllib.parse import urlsplit
            host=urlsplit(origin).netloc
            if host!=request.headers.get("host"):
                return JSONResponse({"detail":"Cross-origin requests are not accepted."},status_code=403)
        length=request.headers.get("content-length")
        if length and (not length.isdigit() or int(length)>8192):
            return JSONResponse({"detail":"Request too large."},status_code=413)
    res=await call_next(request)
    res.headers["Cache-Control"]="no-store"
    res.headers["X-Content-Type-Options"]="nosniff"
    res.headers["Referrer-Policy"]="no-referrer"
    res.headers["X-Frame-Options"]="DENY"
    res.headers["Content-Security-Policy"]="default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; connect-src 'self'; form-action 'self'"
    return res
