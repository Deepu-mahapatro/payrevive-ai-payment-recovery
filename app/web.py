"""Single-origin development server. Bind to loopback, one process only."""
import csv
import logging
import os
import time
import uuid
from urllib.parse import urlsplit
from typing import Literal

from dotenv import load_dotenv
from fastapi import BackgroundTasks, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.workspace.store import ROOT, database, initialize
load_dotenv(ROOT / ".env")
from app.workspace import assistant, auth, events, gateway as provider
from app.workspace.ledger import ledger, reconcile_settled_orders
from app.workspace.lab import run

connected = bool(os.getenv("DATABASE_URL"))
if connected:
    from app.main import app
else:
    app = FastAPI(title="PayRevive local workspace")

    @app.get("/health")
    def health():
        return {"status": "healthy", "mode": "local"}

initialize()
provider.initialize_gateway()
events.initialize()
public = {"/workspace/config","/workspace/signin","/workspace/signup","/health",
          os.getenv("API_PREFIX","/api/v1").rstrip("/")+"/webhooks/razorpay"}


@app.middleware("http")
async def guard(request: Request, call_next):
    path = request.url.path
    if request.method=="POST" and events.ROUTE.fullmatch(path):
        return await call_next(request)
    origin = request.headers.get("origin")
    if path not in public or path.startswith("/workspace"):
        if request.headers.get("host") != urlsplit(auth.ORIGIN).netloc or (
            origin and origin != auth.ORIGIN
        ) or request.headers.get("sec-fetch-site") == "cross-site" and request.method != "GET":
            return JSONResponse({"detail":"Open "+auth.ORIGIN}, 403)
        if not auth.PUBLISHABLE and request.client.host not in ("127.0.0.1","::1"):
            return JSONResponse({"detail":"Local access only"}, 403)
    if path not in public and not (path == "/" or path in PAGES or
                                   path.startswith(("/css/","/js/"))):
        user = await auth.identity(request)
        if not user:
            return JSONResponse({"detail":"Sign in to continue"},401)
        if not user[1] and not path.startswith("/workspace/"):
            return JSONResponse({"detail":"Owner access required"},403)
        request.state.user = user
    if path.startswith("/workspace/connections") and request.method in {"PUT","POST","DELETE"}:
        if origin != auth.ORIGIN or (not origin.startswith("https://") and
                                     origin != "http://127.0.0.1:8001"):
            return JSONResponse({"detail":"Open Settings on the trusted workspace origin."},403)
    response = await call_next(request)
    if response.status_code < 300 and request.method in {"PUT","DELETE","POST"} and hasattr(request.state,"user") and (path.startswith("/workspace/connections/") or path=="/workspace/preferences"):
        event=path.removeprefix("/workspace/").replace("/"," ")
        with database() as db:
            db.execute("INSERT INTO activity VALUES(?,?,?)",(request.state.user[0],event+" · "+{"PUT":"saved","DELETE":"disconnected","POST":"updated"}[request.method],time.time()))
    response.headers["Cache-Control"] = ("public, max-age=86400" if path.startswith("/css/fonts/") else
                                         "no-cache" if path.startswith(("/css/", "/js/")) else "no-store")
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/workspace/config")
def config():
    return {"key":auth.PUBLISHABLE,"issuer":auth.ISSUER,"groq":bool(os.getenv("GROQ_API_KEY","").strip())}


@app.post("/workspace/signup")
@app.post("/workspace/signin")
async def login(request: Request, data: auth.Credentials, response: Response):
    if auth.PUBLISHABLE:
        raise HTTPException(403,"Use Clerk.")
    token = await run_in_threadpool(auth.local_login,data,request.url.path.endswith("signup"))
    response.set_cookie("pr_session",token,httponly=True,samesite="strict",max_age=28800)
    return {"ok":True}


@app.post("/workspace/logout")
def logout(request: Request, response: Response):
    with database() as db:
        db.execute("DELETE FROM sessions WHERE token=?",
                   (auth.token_hash(request.cookies.get("pr_session","")),))
    response.delete_cookie("pr_session")
    return {"ok":True}


def sources(uid,owner):
    return ["synthetic", *configured_modes(uid)] + (["stored"] if owner and connected else [])


def configured_modes(uid):
    active=provider.configured(uid)
    return [mode for mode in ("test","live") if mode in active]


def linked(uid,owner):
    if not (owner and connected and "test" in provider.configured(uid)):
        return False
    _,key,secret=provider.credentials(uid,"test")
    return key==os.getenv("RAZORPAY_KEY_ID") and secret==os.getenv("RAZORPAY_KEY_SECRET")


@app.post("/gateway/events/{token}")
async def events_in(request: Request,token:str):
    return await events.receive(request,token)


@app.post("/workspace/connections/{mode}/webhook")
def configure_events(request: Request,mode: Literal["test","live"]):
    return events.setup(request.state.user[0],mode)


@app.put("/workspace/connections/{mode}")
async def attach(request: Request, mode: Literal["test","live"]):
    uid,owner=request.state.user
    try:
        body=await request.json()
        if not isinstance(body,dict):
            raise ValueError()
        if mode=="test" and owner and connected and body.get("use_server") is True:
            key,secret=os.getenv("RAZORPAY_KEY_ID",""),os.getenv("RAZORPAY_KEY_SECRET","")
        else:
            key,secret=body.get("key","").strip(),body.get("secret","").strip()
    except (AttributeError,ValueError):
        raise HTTPException(422,"Invalid connection settings.")
    await provider.connect(uid,mode,key,secret)
    return {"connected":True}


@app.delete("/workspace/connections/{mode}")
def detach(request: Request, mode: Literal["test","live"]):
    provider.disconnect(request.state.user[0],mode)
    return {"connected":False}


@app.post("/workspace/connections/{mode}/check")
async def check_connection(request: Request,mode: Literal["test","live"]):
    uid=request.state.user[0]
    binding,key,secret=provider.credentials(uid,mode)
    data=await provider.call(mode,key,secret,"payments?count=1")
    if not isinstance(data.get("items"),list):
        raise HTTPException(502,"Unable to validate payment read access.")
    with database() as db:
        if not db.execute("UPDATE connections SET checked=? WHERE uid=? AND mode=? AND binding=?",
                          (time.time(),uid,mode,binding)).rowcount:
            raise HTTPException(409,"Connection changed. Reload Settings.")
    return {"connected":True}


@app.get("/workspace/me")
def me(request: Request):
    uid,owner = request.state.user
    with database() as db:
        prefs = db.execute("SELECT * FROM preferences WHERE uid=?",(uid,)).fetchone()
    allowed = sources(uid,owner)
    import sys
    from importlib.util import find_spec
    ready=sys.version_info[:2]==(3,13) and all(find_spec(k) for k in ("shap","xgboost","sklearn","cloudpickle"))
    with database() as db:
        history=[dict(x) for x in db.execute("SELECT event,created FROM activity WHERE uid=? ORDER BY rowid DESC LIMIT 10",(uid,))]
        sync={x["mode"]:x["last_sync"] for x in db.execute("SELECT mode,last_sync FROM connections WHERE uid=?",(uid,))}
    masked={}
    for mode in configured_modes(uid):
        try:
            masked[mode]="••••"+provider.credentials(uid,mode)[1][-4:]
        except HTTPException:
            masked[mode]="Reconnect account"
    return {"key_ends":masked,"events":history,"sync":sync,"model_packages":ready,"owner":owner,"webhooks":events.settings(uid),"connections":provider.configured(uid),"archive":owner and connected,"account":uid.split(":",1)[1],"sources":allowed,
            "name":prefs["name"] if prefs else "", "zone":prefs["zone"] if prefs else "Asia/Kolkata",
            "source":prefs["source"] if prefs and prefs["source"] in allowed else allowed[0]}


class Preferences(BaseModel):
    name: str = Field(max_length=60)
    zone: Literal["Asia/Kolkata","UTC"]
    source: str


@app.put("/workspace/preferences")
def save(request: Request, data: Preferences):
    uid,owner = request.state.user
    if data.source not in sources(uid,owner):
        raise HTTPException(403,"Source unavailable")
    with database() as db:
        db.execute("INSERT OR REPLACE INTO preferences VALUES(?,?,?,?)",
                   (uid,data.name.strip(),data.zone,data.source))
    return me(request)


@app.get("/workspace/ledger")
async def records(request: Request, source: str):
    return await read_rows(request,source)


async def read_rows(request,source,*,snapshot=False):
    uid,owner = request.state.user
    if source not in sources(uid,owner):
        raise HTTPException(403,"Source unavailable for this account. Check Settings.")
    try:
        if source in ("test","live"):
            shared=source=="test" and linked(uid,owner)
            items=(await run_in_threadpool(provider.snapshot,uid,source,shared) if snapshot else
                   await provider.refresh(uid,source,linked=shared))
            if shared:
                archived=await ledger(uid,"test")
                lookup={r["payment_id"]:r for r in archived}
                by_id={r["payment_id"]:r for r in items}
                for pid,row in lookup.items():
                    if pid not in by_id:
                        by_id[pid]=row
                    elif row.get("prediction_id") or row.get("processing") or row.get("verified_test_recovery"):
                        gateway_row=by_id[pid]
                        by_id[pid]={**row,**{k:gateway_row[k] for k in ("amount_due","order_status","attempts","status","captured")}}
                        if row.get("diagnosis_status") in (None,"BLOCKED") and gateway_row.get("status")=="failed" and not row.get("predicted_cause"):
                            merged=by_id[pid]
                            if gateway_row.get("read_only_review"):
                                merged["original_diagnosis"]=row.get("diagnosis_status") or "PENDING"
                                merged["original_predicted_at"]=row.get("predicted_at")
                                merged["original_prediction_id"]=row.get("prediction_id")
                                for key in ("read_only_review","features","compatibility","diagnosis_status","block_reasons","diagnosis_ms","predicted_at","predicted_cause","model_version","confidence","explanation","prediction_id"):
                                    merged[key]=gateway_row.get(key)
                            elif gateway_row.get("samples") is None and gateway_row.get("features"):
                                if not (gateway_row.get("compatibility") or {}).get("missing_features") or "INVALID_PAYMENT_EVIDENCE" in gateway_row.get("block_reasons",[]):
                                    for key in ("features","compatibility","block_reasons"):
                                        merged[key]=gateway_row.get(key)
                            elif gateway_row.get("samples") is not None:
                                from app.ml.feature_engineering import RAW_FEATURES
                                f={**gateway_row["features"],**{k:v for k,v in (row.get("features") or {}).items() if v is not None}}
                                merged.update(features=f,samples=gateway_row["samples"],feature_origin=gateway_row["feature_origin"],
                                    compatibility={**(row.get("compatibility") or {}),**gateway_row["compatibility"],
                                       "available_feature_count":sum(f.get(k) is not None for k in RAW_FEATURES),
                                       "missing_features":[k for k in RAW_FEATURES if f.get(k) is None]})
                    else:
                        by_id[pid]["archived"]=True
                items=sorted(by_id.values(),key=lambda r:r["created_at"],reverse=True)
            return {"items":reconcile_settled_orders(items)}
        items=await ledger(uid,source)
        return {"items":reconcile_settled_orders(items) if source=="stored" else items}
    except HTTPException:
        raise
    except Exception as exc:
        logging.error("Ledger unavailable (%s)",type(exc).__name__)
        raise HTTPException(503,"Ledger unavailable. Check database connection and Alembic migrations.") from exc


@app.post("/workspace/assistant")
async def chat(request: Request, query: assistant.Question):
    if request.headers.get("origin") != auth.ORIGIN:
        raise HTTPException(403,"Use the signed-in workspace.")
    assistant.throttle(request.state.user[0])
    import json
    from fastapi.responses import StreamingResponse
    uid,owner=request.state.user
    if query.source not in sources(uid,owner):
        raise HTTPException(403,"Source unavailable for this account.")
    with database() as db:
        prefs=db.execute("SELECT zone FROM preferences WHERE uid=?",(uid,)).fetchone()
    active=provider.configured(uid)
    hooks=events.settings(uid)
    connections={k:("event path configured" if k in hooks else "periodic refresh") if k in active else None for k in ("test","live")}
    async def respond():
        rows=[] if query.page=="settings" else (await read_rows(request,query.source,snapshot=True))["items"]
        return await assistant.answer(query,rows,connections=connections,zone=prefs[0] if prefs else "Asia/Kolkata")
    if "application/x-ndjson" not in request.headers.get("accept",""):
        return await respond()
    async def stream():
        yield '{"progress":"Checking the selected workspace…"}\n'
        try:
            result=await respond()
            answer=result.pop("answer")
            yield json.dumps(result)+"\n"
            for line in answer.splitlines(keepends=True):
                if await request.is_disconnected():return
                yield json.dumps({"delta":line})+"\n"
        except HTTPException as exc:
            yield json.dumps({"error":exc.detail})+"\n"
    return StreamingResponse(stream(),media_type="application/x-ndjson",headers={"X-Accel-Buffering":"no"})


@app.get("/workspace/evaluation")
def evaluation():
    with (ROOT/"artifacts/metrics/shap_local_records.csv").open() as f:
        return list(csv.DictReader(f))


@app.post("/workspace/recheck")
async def recheck(request: Request, source: str, payment_id: str):
    from datetime import datetime
    uid,owner = request.state.user
    if source not in ("test","stored") or not owner or not connected or (source=="test" and not linked(uid,owner)):
        raise HTTPException(403,"Rechecks require a connected test or stored ledger.")
    row = next((r for r in await ledger(uid,source) if r["payment_id"]==payment_id),None)
    if not row or row["status"] != "failed":
        raise HTTPException(404,"Failed payment unavailable")
    from app.workspace.evidence import supplement
    known = {k:row[k] for k in ("error_source","error_step","error_reason")}
    known["payment_method"] = row["method"]
    known.update({k:v for k,v in (row.get("features") or {}).items() if v is not None})
    try:
        features = supplement(payment_id,row["amount"],datetime.fromisoformat(row["created_at"]),known)
    except (KeyError,TypeError,ValueError,AttributeError):
        raise HTTPException(422,"The evidence file is invalid or conflicts with this payment.")
    if not features:
        raise HTTPException(409,"No matching evidence file. See the README for required inputs.")
    from app.services.diagnosis_service import diagnosis_service
    result = await run_in_threadpool(diagnosis_service.diagnose_features,payment_id,features)
    return result.to_dict()


class Scenario(BaseModel):
    payment_id: str = Field(pattern=r"^pay_[a-zA-Z0-9]+$",max_length=120)
    inputs: dict[str, bool | int | float | str] = Field(max_length=14)


@app.post("/workspace/scenario")
async def scenario(request: Request, body: Scenario):
    """Ephemeral Test-only what-if. Never enqueue or persist a prediction."""
    if request.headers.get("origin")!=auth.ORIGIN:
        raise HTTPException(403,"Use the signed-in workspace.")
    assistant.throttle(request.state.user[0])
    rows=(await records(request,"test"))["items"]
    row=next((r for r in rows if r["payment_id"]==body.payment_id and r["status"]=="failed"),None)
    if not row:
        raise HTTPException(404,"Test failure unavailable")
    from app.ml.feature_engineering import RAW_FEATURES
    from app.workspace.evidence import infer
    known={k:v for k,v in (row.get("features") or {}).items() if k in RAW_FEATURES and v is not None}
    if not body.inputs or set(body.inputs)!=set(RAW_FEATURES)-known.keys():
        raise HTTPException(422,"Inputs changed. Refresh and supply only missing values.")
    from app.features.feature_schema import build_feature_schema
    from app.core.exceptions import FeatureValidationError
    try:
        data=build_feature_schema({**known,**body.inputs}).to_model_input()
    except (ValueError,TypeError,FeatureValidationError):
        raise HTTPException(422,"Check categories, counts and rates between 0 and 1.")
    if (data["bank_success_rate_1h"] == 1) != (data["bank_failure_count_1h"] == 0):
        raise HTTPException(422,"For the same hour, 100% bank success requires zero failures and a lower rate requires at least one failure.")
    if data["customer_success_rate_30d"] == 1 and data["customer_failure_count_7d"] > 0:
        raise HTTPException(422,"A customer with a failure in the last seven days cannot have 100% success over 30 days.")
    result=await run_in_threadpool(infer,"pay_sandboxpreview",data)
    return dict(preview=True,inputs=len(data),result=result)


class Batch(BaseModel):
    size: Literal[1,10,100,500]
    seed: int = Field(ge=1,le=999999)
    rupees: int = Field(ge=1,le=100000)


@app.post("/workspace/runs",status_code=202)
def start(request: Request, data: Batch, background: BackgroundTasks):
    uid = request.state.user[0]
    identifier = uuid.uuid4().hex
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM runs WHERE state='running'").fetchone():
            raise HTTPException(409,"A model run is in progress. Try again later.")
        db.execute("INSERT INTO runs VALUES(?,?,'running',?,0,?,NULL,NULL)",
                   (identifier,uid,data.size,time.time()))
    background.add_task(run,identifier,data.size,data.rupees,data.seed)
    return {"id":identifier}


@app.get("/workspace/runs")
def progress(request: Request):
    with database() as db:
        row = db.execute("SELECT id,state,requested,completed,error FROM runs WHERE uid=? ORDER BY created DESC LIMIT 1",
                         (request.state.user[0],)).fetchone()
    return dict(row) if row else {}


class Order(BaseModel):
    paise: int = Field(ge=100,le=10000000,strict=True)


@app.post("/workspace/backfill")
async def backfill(request: Request,payment_id:str):
    uid,owner=request.state.user
    if not owner or not connected:
        raise HTTPException(403,"Requires the development ledger owner.")
    from sqlalchemy import text
    from app.db.session import AsyncSessionLocal
    from app.services.outbox_service import outbox_service
    from app.core.constants import SIMULATION_ONLY,EXECUTION_AUTHORIZED,AUTOMATIC_PAYMENT_RETRY_ALLOWED
    if not SIMULATION_ONLY or EXECUTION_AUTHORIZED or AUTOMATIC_PAYMENT_RETRY_ALLOWED:
        raise HTTPException(403,"Only available in simulation-only deployments.")
    async with AsyncSessionLocal() as session,session.begin():
        found=await session.scalar(text("""
          SELECT p.id FROM payments p WHERE p.razorpay_payment_id=:pid AND p.status='failed'
          AND NOT EXISTS (SELECT 1 FROM predictions pr WHERE pr.payment_id=p.id)
          AND NOT EXISTS (SELECT 1 FROM task_executions t WHERE t.payment_id=:pid
                          AND t.status IN ('running','retrying','pending'))
          AND NOT EXISTS (SELECT 1 FROM task_outbox t WHERE t.payload->>'payment_id'=:pid
                          AND t.status IN ('pending','publishing'))
          FOR UPDATE"""),{"pid":payment_id})
        if found is None:
            raise HTTPException(409,"Already diagnosed, processing or unavailable. Refresh this case.")
        task=await outbox_service.enqueue_payment_diagnosis(session,payment_id=payment_id)
        return {"status":task.status}


def gateway(request):
    if "test" not in provider.configured(request.state.user[0]):
        raise HTTPException(403,"Connect Razorpay Test in Settings.")
    return request.state.user[0]


@app.post("/workspace/order")
async def checkout(request: Request, data: Order):
    uid = gateway(request)
    if not linked(*request.state.user):
        return await provider.create(uid,data.paise)
    from app.db.session import AsyncSessionLocal
    from app.schemas.order import OrderCreateRequest
    from app.services.razorpay_service import create_order_async
    async with AsyncSessionLocal() as session:
        order = await create_order_async(session,OrderCreateRequest(amount=data.paise))
    with database() as db:
        db.execute("INSERT INTO checkout VALUES(?,?,?,?)",(order.order_id,uid,data.paise,time.time()))
    return {"key":os.environ["RAZORPAY_KEY_ID"],"order_id":order.order_id,"amount":order.amount,"currency":"INR"}


@app.post("/workspace/verify")
@app.post("/workspace/sync")
async def verify(request: Request, data: dict):
    uid = gateway(request)
    if not linked(*request.state.user):
        return await provider.reconcile(uid,data,request.url.path.endswith("/verify"))
    from app.db.session import AsyncSessionLocal
    from app.schemas.payment import PaymentVerifyRequest
    from app.services.razorpay_service import verify_payment_async,get_order_payments_async
    with database() as db:
        order = db.execute("SELECT order_id FROM checkout WHERE uid=? AND order_id=?",
                           (uid,str(data.get("razorpay_order_id")))).fetchone()
    if not order:
        raise HTTPException(404,"Unknown checkout")
    async with AsyncSessionLocal() as session:
        if request.url.path.endswith("/sync"):
            await get_order_payments_async(session,order[0])
            return {"synced":True}
        try:
            body = PaymentVerifyRequest.model_validate(data)
        except ValueError:
            raise HTTPException(422,"Invalid checkout response")
        result=await verify_payment_async(session,body,order[0])
        await get_order_payments_async(session,order[0])
        return result



def test_recovery_owner(request):
    uid, owner = request.state.user

    if not linked(uid, owner):
        raise HTTPException(
            403, "Linked Test workspace owner required"
        )

    if request.method == "POST":
        if request.headers.get("origin") != auth.ORIGIN:
            raise HTTPException(403, "Invalid request origin")

    return uid


@app.post("/workspace/test-recovery/authorize")
async def authorize_test_recovery(request: Request, data: dict):
    uid = test_recovery_owner(request)

    payment_id = str(data.get("payment_id", ""))

    if not payment_id.startswith("pay_"):
        raise HTTPException(422, "Invalid payment ID")

    if data.get("confirm") is not True:
        raise HTTPException(422, "Manual approval required")

    from app.services.verified_test_recovery_service import authorize_recovery
    return await authorize_recovery(payment_id, uid)


@app.post("/workspace/test-recovery/verify")
async def verify_test_recovery(request: Request, data: dict):
    uid = test_recovery_owner(request)

    payment_id = str(data.get("original_payment_id", ""))

    checkout = {
        key: data.get(key)
        for key in (
            "razorpay_order_id",
            "razorpay_payment_id",
            "razorpay_signature",
        )
    }

    from app.services.verified_test_recovery_service import verify_recovery
    return await verify_recovery(
        payment_id, uid, checkout
    )


@app.get("/workspace/test-recovery/summary")
async def verified_test_recovery_summary(request: Request):
    uid = test_recovery_owner(request)
    from app.recovery.automatic.summary import get_recovery_summary
    from app.services.verified_test_recovery_service import recovery_summary
    result = await recovery_summary(uid)
    result.update(await get_recovery_summary(uid))
    return result



@app.get("/workspace/test-recovery/case/{payment_id}")
async def verified_recovery_case(payment_id: str, request: Request):
    uid = test_recovery_owner(request)

    from app.recovery.automatic.summary import get_recovery_case


    result = await get_recovery_case(payment_id, uid)

    return {"recovery": result}



@app.post("/workspace/automatic-recovery/prepare")
async def prepare_automatic_recovery(
    request: Request,
    data: dict,
):
    uid = test_recovery_owner(request)
    from starlette.concurrency import run_in_threadpool
    from razorpay_integration.client import client

    from app.recovery.automatic.config import (
        automatic_test_enabled,
    )

    from app.recovery.automatic.orchestrator import (
        prepare_recovery,
    )


    if not automatic_test_enabled():
        raise HTTPException(
            403, "Automatic Test recovery disabled"
        )

    payment_id = str(data.get("payment_id", ""))

    if not payment_id.startswith("pay_"):
        raise HTTPException(422, "Invalid payment ID")

    payment = await run_in_threadpool(
        client.payment.fetch,
        payment_id,
    )

    order_id = payment.get("order_id")

    with database() as db:
        owned = db.execute(
            "SELECT order_id FROM checkout "
            "WHERE uid=? AND order_id=?",
            (uid, order_id),
        ).fetchone()

    if not owned:
        raise HTTPException(
            403, "Order ownership not verified"
        )

    return await prepare_recovery(
        payment_id=payment_id,
        workspace_id=uid,
        authorized_order_id=order_id,
    )



@app.get("/workspace/automatic-recovery/case/{payment_id}")
async def automatic_recovery_case(payment_id: str, request: Request):
    uid = test_recovery_owner(request)

    from app.db.session import AsyncSessionLocal
    from app.recovery.automatic.repository import (
        AutomaticRecoveryRepository,
    )


    async with AsyncSessionLocal() as session:

        repo = AutomaticRecoveryRepository(session)

        record = await repo.get(payment_id, uid)

        if record is None:
            return {"recovery": None}

        from app.recovery.automatic.case_status import explain
        record = dict(record, reason=explain(record))
        fields = (
            "reason",
            "predicted_cause",
            "original_payment_id",
            "selected_action",
            "status",
            "confidence",
            "action_scores",
            "outstanding_amount_paise",
            "recovered_amount_paise",
            "outcome_verified",
            "attribution_verified",
            "posterior_updated",
            "reward",
        )

        return {
            "recovery": {
                field: record.get(field)
                for field in fields
            }
        }


@app.post("/workspace/automatic-recovery/checkout")
async def open_auto_checkout(request: Request, data: dict):
    uid = test_recovery_owner(request)
    from app.recovery.automatic.checkout_flow import handle
    return await handle(uid,data)


@app.post("/workspace/automatic-recovery/verify-checkout")
async def finish_auto_checkout(request: Request, data: dict):
    uid = test_recovery_owner(request)
    from app.recovery.automatic.checkout_flow import handle
    return await handle(uid,data,verify=True)


@app.post("/workspace/automatic-recovery/reconcile")
async def reconcile_auto_checkout(request: Request, data: dict):
    uid = test_recovery_owner(request)
    from app.recovery.automatic.checkout_flow import reconcile
    return await reconcile(uid, data.get("original_payment_id"))


PAGES = {"/"+p.name for p in (ROOT/"frontend").glob("*.html")}
app.mount("/",StaticFiles(directory=ROOT/"frontend",html=True))
