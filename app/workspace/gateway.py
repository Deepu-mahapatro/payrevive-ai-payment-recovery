"""Account-specific Razorpay connections. Only Test may create orders."""
import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from fastapi import HTTPException

from .store import database


def initialize_gateway():
    with database() as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS connections(
          uid TEXT, mode TEXT, binding TEXT UNIQUE, encrypted BLOB, checked REAL,
          PRIMARY KEY(uid,mode));
        CREATE TABLE IF NOT EXISTS gateway_diagnoses(
          binding TEXT, pid TEXT, fingerprint TEXT, result TEXT, PRIMARY KEY(binding,pid));
        CREATE TABLE IF NOT EXISTS test_orders(
          binding TEXT, order_id TEXT, amount INTEGER, PRIMARY KEY(binding,order_id));
        CREATE TABLE IF NOT EXISTS gateway_history(
          binding TEXT, payment_id TEXT, created INTEGER, payload TEXT,
          PRIMARY KEY(binding,payment_id));
        """)
        if "last_sync" not in {r[1] for r in db.execute("PRAGMA table_info(connections)")}:
            db.execute("ALTER TABLE connections ADD COLUMN last_sync REAL")


def vault():
    try:
        from cryptography.fernet import Fernet
    except ImportError:
        raise HTTPException(503,"Install cryptography in the Ubuntu environment first.")
    folder = Path(os.getenv("PAYREVIVE_KEY_DIR",Path.home()/".config"/"payrevive"))
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    keyfile = folder/"credentials.key"
    if not keyfile.exists():
        with open(keyfile,"xb",opener=lambda path,flags:os.open(path,flags,0o600)) as f:
            f.write(Fernet.generate_key())
    if keyfile.stat().st_mode & 0o077:
        raise HTTPException(503,"The Ubuntu credential key must be private to this user.")
    return Fernet(keyfile.read_bytes())


def configured(uid):
    with database() as db:
        return {row["mode"]:row["checked"] for row in db.execute(
            "SELECT mode,checked FROM connections WHERE uid=?",(uid,))}


def credentials(uid,mode):
    with database() as db:
        row=db.execute("SELECT * FROM connections WHERE uid=? AND mode=?",(uid,mode)).fetchone()
    if not row:
        raise HTTPException(409,"Connect this source in Settings.")
    try:
        owner,kind,key,secret=json.loads(vault().decrypt(row["encrypted"]))
        if (owner,kind)!=(uid,mode):
            raise ValueError()
    except Exception:
        raise HTTPException(409,"Reconnect this source in Settings.") from None
    return row["binding"],key,secret


async def call(mode,key,secret,path,body=None):
    if mode not in {"test","live"} or not key.startswith("rzp_"+mode+"_"):
        raise HTTPException(422,"Key mode does not match the selected environment.")
    if body is not None and (mode!="test" or path!="orders"):
        raise HTTPException(403,"Live access is read only.")
    try:
        async with httpx.AsyncClient(base_url="https://api.razorpay.com/v1/",
                                    timeout=12,trust_env=False,follow_redirects=False,
                                    auth=(key,secret)) as client:
            response=await (client.get(path) if body is None else client.post(path,json=body))
        if response.status_code in (401,403):
            raise HTTPException(403,"Razorpay refused access. Check the key pair and its permissions.")
        if response.status_code==429:
            raise HTTPException(429,"Gateway rate limit reached. Wait before refreshing.")
        response.raise_for_status()
        data=response.json()
        if not isinstance(data,dict):
            raise ValueError()
        return data
    except (httpx.HTTPError,ValueError):
        raise HTTPException(502,"Razorpay request failed. Check connectivity and refresh.") from None


async def connect(uid,mode,key,secret):
    if mode not in ("live","test") or not re.fullmatch("rzp_"+mode+"_[A-Za-z0-9]{6,80}",key):
        raise HTTPException(422,f"Use a Razorpay {mode.title()} key starting with rzp_{mode}_. Test keys only work in Test. Keep the original prefix.")
    if not 8<=len(secret)<=256 or not secret.isascii() or not secret.isprintable():
        raise HTTPException(422,"Enter the matching key secret.")
    data=await call(mode,key,secret,"payments?count=1")
    if not isinstance(data.get("items"),list):
        raise HTTPException(502,"Unable to validate payment read access.")
    binding=hashlib.sha256(json.dumps([uid,mode,key]).encode()).hexdigest()
    encrypted=vault().encrypt(json.dumps([uid,mode,key,secret]).encode())
    with database() as db:
        db.execute("DELETE FROM hooks WHERE binding IN (SELECT binding FROM connections WHERE uid=? AND mode=? AND binding<>?)",(uid,mode,binding))
        db.execute("INSERT OR REPLACE INTO connections(uid,mode,binding,encrypted,checked) VALUES(?,?,?,?,?)",
                   (uid,mode,binding,encrypted,time.time()))


def disconnect(uid,mode):
    with database() as db:
        db.execute("DELETE FROM hooks WHERE binding IN (SELECT binding FROM connections WHERE uid=? AND mode=?)",(uid,mode))
        db.execute("DELETE FROM connections WHERE uid=? AND mode=?",(uid,mode))
        db.execute("UPDATE preferences SET source='synthetic' WHERE uid=? AND source=?",(uid,mode))


async def create(uid,amount):
    binding,key,secret=credentials(uid,"test")
    order=await call("test",key,secret,"orders",dict(amount=amount,currency="INR",
                                                     receipt="pr_"+secrets.token_hex(14)))
    oid=order.get("id","")
    if not re.fullmatch("order_[A-Za-z0-9]+",oid) or order.get("amount")!=amount or order.get("currency")!="INR":
        raise HTTPException(502,"Order verification failed.")
    with database() as db:
        db.execute("INSERT INTO test_orders VALUES(?,?,?)",(binding,oid,amount))
    return dict(order_id=oid,amount=amount,currency="INR",key=key)


def project(payment,order):
    fields="amount currency method captured status error_code error_step error_source error_description error_reason order_id".split()
    r={k:payment.get(k) for k in fields}
    r.update(payment_id=payment["id"],created_at=datetime.fromtimestamp(payment["created_at"],timezone.utc).isoformat(),
             verified_paise=0,order_status=order.get("status"),amount_due=order.get("amount_due"),
             attempts=order.get("attempts"))
    if r["status"]=="failed":
        inputs={k:r.get(k) for k in ("error_step","error_source","error_reason")}
        inputs["payment_method"]=r["method"]
        from app.ml.feature_engineering import RAW_FEATURES
        missing=[k for k in RAW_FEATURES if inputs.get(k) is None]
        r.update(features=inputs,diagnosis_status="BLOCKED",block_reasons=["INCOMPLETE_ML_FEATURES"],
                 compatibility=dict(missing_features=missing),execution_authorized=False,
                 execution_performed=False,selection_method="SAFETY_ROUTING")
        paid=r["order_status"]=="paid" or r["amount_due"]==0
        r["selected_action"]="STOP_RETRY" if paid else "MANUAL_REVIEW"
        r["decision_status"]="STOP_RETRY" if paid else "MANUAL_REVIEW_REQUIRED"
        r["execution_reasons"]=["ORDER_ALREADY_PAID" if r["order_status"]=="paid" else
                                "NO_OUTSTANDING_AMOUNT" if paid else "INCOMPLETE_ML_FEATURES"]
        r["decision_evidence"]={"origin":"Read-only gateway assessment","reason":r["execution_reasons"][0]}
        r["assessment_only"]=True
    return r


def cache(uid,mode,binding,payments,orders):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM connections WHERE uid=? AND mode=? AND binding=?",
                          (uid,mode,binding)).fetchone():
            raise HTTPException(409,"Connection changed. Reload the page.")
        for p in payments:
            if p.get("currency")!="INR" or not re.fullmatch("pay_[A-Za-z0-9]+",p.get("id","")):
                continue
            row=project(p,orders.get(p.get("order_id"),{}))
            if mode=="test":
                old=db.execute("SELECT payload FROM gateway_history WHERE binding=? AND payment_id=?",(binding,p["id"])).fetchone()
                prev=json.loads(old[0]) if old else {}
                row["_seen"]=prev.get("_seen",time.time()) if prev.get("status")==row["status"] else time.time()
                row["_bank"]=p.get("bank")
                if p.get("customer_id"):
                    row["_customer"]=hmac.new(binding.encode(),p["customer_id"].encode(),"sha256").hexdigest()
            db.execute("INSERT OR REPLACE INTO gateway_history VALUES(?,?,?,?)",
                       (binding,p["id"],p["created_at"],json.dumps(row)))
        history = [json.loads(row[0]) for row in db.execute(
            "SELECT payload FROM gateway_history WHERE binding=? ORDER BY created DESC,payment_id",(binding,))]


    # A later capture may settle a previously failed order.
    for row in history:
        order=orders.get(row.get("order_id"))
        if order and (row.get("order_status"),row.get("amount_due"),row.get("attempts")) != (order.get("status"),order.get("amount_due"),order.get("attempts")):
            row.update(order_status=order.get("status"),amount_due=order.get("amount_due"),attempts=order.get("attempts"))
            if row.get("assessment_only") and (order.get("status")=="paid" or order.get("amount_due")==0):
                row.update(selected_action="STOP_RETRY",decision_status="STOP_RETRY",
                           execution_reasons=["ORDER_ALREADY_PAID"],decision_evidence={"reason":"ORDER_ALREADY_PAID"})
            with database() as db:
                db.execute("UPDATE gateway_history SET payload=? WHERE binding=? AND payment_id=?",
                           (json.dumps(row),binding,row["payment_id"]))
    return history


async def reconcile(uid,data,verify):
    binding,key,secret=credentials(uid,"test")
    oid=str(data.get("razorpay_order_id",""))
    with database() as db:
        trusted=db.execute("SELECT * FROM test_orders WHERE binding=? AND order_id=?",(binding,oid)).fetchone()
    if not trusted:
        raise HTTPException(404,"Unknown test checkout.")
    pid=str(data.get("razorpay_payment_id",""))
    if verify:
        expected=hmac.new(secret.encode(),(trusted["order_id"]+"|"+pid).encode(),"sha256").hexdigest()
        if not hmac.compare_digest(expected.encode(),str(data.get("razorpay_signature","")).encode()):
            raise HTTPException(422,"Checkout signature did not match.")
    order=await call("test",key,secret,"orders/"+oid)
    items=(await call("test",key,secret,"orders/"+oid+"/payments")).get("items",[])
    if (order.get("id")!=oid or order.get("amount")!=trusted["amount"] or order.get("currency")!="INR"
            or any(p.get("order_id")!=oid or p.get("currency")!="INR" for p in items)):
        raise HTTPException(409,"Order mismatch.")
    cache(uid,"test",binding,items,{oid:order})
    if not verify:
        return {"synced":True}
    match=next((p for p in items if p.get("id")==pid),None)
    if not match or match.get("amount")!=trusted["amount"]:
        raise HTTPException(409,"Payment not confirmed. Refresh Test payments.")
    return dict(verified=True,payment_status=match["status"],captured=bool(match.get("captured")))


async def refresh(uid,mode,*,linked=False):
    binding,key,secret=credentials(uid,mode)
    payments=(await call(mode,key,secret,"payments?count=100")).get("items")
    if not isinstance(payments,list):
        raise HTTPException(502,"Unexpected payment list.")
    ids={p["order_id"] for p in payments if p.get("order_id") and p.get("currency")=="INR"
         and re.fullmatch("order_[A-Za-z0-9]+",p["order_id"])}
    with database() as db:
        known={r["order_id"]:r for row in db.execute(
            "SELECT payload FROM gateway_history WHERE binding=?",(binding,))
            if (r:=json.loads(row[0])).get("order_status")=="paid"}
    orders={oid:{"status":"paid","attempts":r.get("attempts"),"amount_due":r.get("amount_due")}
            for oid,r in known.items()}
    sem=asyncio.Semaphore(4)
    async def fetch(oid):
        async with sem:
            detail=await call(mode,key,secret,"orders/"+oid)
            if detail.get("id")!=oid or detail.get("currency")!="INR":
                raise HTTPException(502,"Unexpected order response.")
            orders[oid]=detail
    await asyncio.gather(*(fetch(i) for i in ids-orders.keys()))
    from starlette.concurrency import run_in_threadpool
    from .evidence import enrich
    rows=cache(uid,mode,binding,payments,orders)
    await run_in_threadpool(enrich,binding,rows,sandbox=mode=="test",linked=linked)
    for row in rows:
        for k in ("_customer","_seen","_bank"):
            row.pop(k,None)
    with database() as db:
        db.execute("UPDATE connections SET last_sync=? WHERE uid=? AND mode=? AND binding=?",(time.time(),uid,mode,binding))
    if credentials(uid,mode)[0]!=binding:
        raise HTTPException(409,"Connection changed. Reload the page.")
    return rows


def snapshot(uid,mode,linked):
    """Last synced ledger, restricted to the active credential binding. No refresh or writes."""
    from .evidence import enrich
    binding=credentials(uid,mode)[0]
    with database() as db:
        rows=[json.loads(r[0]) for r in db.execute("SELECT payload FROM gateway_history WHERE binding=? ORDER BY created DESC,payment_id",(binding,))]
    enrich(binding,rows,sandbox=mode=="test",linked=linked,readonly=True)
    if credentials(uid,mode)[0]!=binding:
        raise HTTPException(409,"Connection changed. Refresh the monitor.")
    return [{k:v for k,v in r.items() if not k.startswith("_")} for r in rows]
