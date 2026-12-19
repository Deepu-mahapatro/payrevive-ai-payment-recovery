"""Isolated gateway contract tests. Uses no real keys, external requests or merchant data."""
import asyncio
import hashlib
import hmac
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

tmp=tempfile.TemporaryDirectory()
origin="http://127.0.0.1:8001"
os.environ.update(PAYREVIVE_AUTH="local",DATABASE_URL="",CLERK_ISSUER="",CLERK_OWNER_ID="",CLERK_PUBLISHABLE_KEY="",
                  WORKSPACE_ORIGIN=origin,PAYREVIVE_STATE=tmp.name,PAYREVIVE_KEY_DIR=tmp.name)
from fastapi.testclient import TestClient
from fastapi import HTTPException
from app.web import app
from app.workspace import gateway
from app.workspace.store import database

def user(email):
    c=TestClient(app,base_url=origin,client=("127.0.0.1",1234),headers={"Origin":origin})
    assert c.post('/workspace/signup',json={"email":email,"password":"temporary-lab-only"}).is_success
    return c

test=dict(key="rzp_test_isolated123",secret="temporary-test-secret")
live=dict(key="rzp_live_isolated123",secret="temporary-live-secret")
attempt=dict(id="pay_one",order_id="order_one",amount=50000,currency="INR",created_at=1750010000,
             method="netbanking",status="failed",captured=False,error_reason="payment_failed",
             error_source="bank",error_step="payment_authorization")
captured=dict(attempt,id="pay_two",status="captured",captured=True)
order=dict(id="order_one",currency="INR",amount=50000,status="paid",amount_due=0,attempts=2)
calls=[]
async def responses(mode,key,secret,path,body=None):
    calls.append((mode,path,body))
    if secret=='invalid-secret':
        raise HTTPException(403,"Invalid")
    assert key.startswith('rzp_'+mode+'_')
    if path=="payments/pay_one": return attempt
    if path.startswith("payments?") or path.endswith("/payments"):
        return dict(items=[attempt,captured] if mode=="test" else [])
    if path=='orders':
        assert mode=='test' and body['amount']==50000
        return order
    assert path=='orders/order_one'
    return order

a,b=user("one@example.invalid"),user("two@example.invalid")
url="/workspace/connections/"
api="/workspace/"
assert a.get(api+"me").json()["sources"]==["synthetic"]
assert a.post(api+"order",json={"paise":50000}).status_code==403
assert a.put(url+"test",json=live).status_code==422
assert a.put(url+"live",json=test,headers={"origin":"https://example.invalid"}).status_code==403
assert a.put(url+"live",json={"secret":1}).status_code==422
try:
    asyncio.run(gateway.call("live",live["key"],live["secret"],"orders",{}))
    raise AssertionError("Live writes were allowed")
except HTTPException as e:
    assert e.status_code==403
with patch.object(gateway,"call",responses):
    assert a.put(url+"test",json=test).is_success
    assert a.put(url+"live",json=live).is_success
    assert a.post(url+"live/check").is_success
    assert a.put(url+"test",json=dict(test,secret='invalid-secret')).status_code==403
    assert set(a.get(api+"me").json()["sources"])=={"test","live","synthetic"}
    assert b.get(api+"ledger?source=test").status_code==403
    assert b.get(api+"ledger?source=live").status_code==403
    assert a.get(api+"ledger?source=live").json()["items"]==[]
    result=a.post(api+"order",json=dict(paise=50000))
    assert result.is_success and result.json()["key"]==test['key']
    data=dict(razorpay_order_id='order_one',razorpay_payment_id='pay_two')
    assert a.post(api+"sync",json=data).is_success
    assert a.post(api+"verify",json=data).status_code==422
    data['razorpay_signature']=hmac.new(test["secret"].encode(),b'order_one|pay_two',hashlib.sha256).hexdigest()
    assert a.post(api+"verify",json=data).json()["captured"]
    assert b.put(url+"test",json=test).is_success
    assert b.post(api+"verify",json=data).status_code==404
    response=a.get(api+"ledger?source=test")
    assert response.is_success,response.text
    rows=response.json()["items"]
    assert len(rows)==2 and rows[0]["selected_action"]=="STOP_RETRY"
    assert len(rows[0]["compatibility"]["missing_features"])==7
    assert rows[0]["assessment_only"] and "outcome_status" not in rows[0]
    assert a.get(api+"ledger?source=live").json()["items"]==[]
    assert test["secret"] not in str(a.get(api+"me").json())
    assert test["secret"].encode() not in (Path(tmp.name)/"workspace.db").read_bytes()
    assert a.put(api+"preferences",json=dict(zone="UTC",name="Tester",source="test")).is_success
    import json
    hook=a.post(url+"test/webhook").json()
    assert hook["secret"] not in a.get(api+"me").text
    assert hook["path"] not in b.get(api+"me").text
    raw=json.dumps({"event":"payment.failed","payload":{"payment":{"entity":{"id":"pay_one"}}}}).encode()
    signature=hmac.new(hook["secret"].encode(),raw,hashlib.sha256).hexdigest()
    outsider=TestClient(app,base_url=origin)
    def send_event(body):
        return outsider.post(hook["path"],content=body,headers={"X-Razorpay-Signature":signature})
    assert send_event(raw+b" ").status_code==403
    assert send_event(raw).json()=={"received":True}
    assert send_event(raw).json()=={"duplicate":True}
    assert a.get(api+"me").json()["webhooks"]["test"]["received"]
    assert a.delete(url+"test").is_success
    assert send_event(raw).status_code==404
    assert a.get(api+"me").json()["source"]=="synthetic"
    assert a.get(api+"ledger?source=test").status_code==403
    assert b.post(url+"test/check").is_success
    assert not any(mode=="live" and body is not None for mode,path,body in calls)
    live_hook=a.post(url+"live/webhook").json()
    assert live_hook['path']!=hook['path']
    assert outsider.post(live_hook['path'],content=raw,headers={"X-Razorpay-Signature":signature}).status_code==403
    sig=hmac.new(live_hook["secret"].encode(),raw,hashlib.sha256).hexdigest()
    assert outsider.post(live_hook['path'],content=raw,headers={"X-Razorpay-Signature":sig}).json()=={"received":True}
    assert a.get(api+"ledger?source=live").json()["items"][0]["selected_action"]=="STOP_RETRY"
    assert not any(mode=="live" and body is not None for mode,path,body in calls)
    assert a.delete(url+"live").is_success
    assert a.get(api+"ledger?source=live").status_code==403
    with database() as db:
        db.execute("INSERT INTO runs VALUES('old','local:one@example.invalid','complete',1,1,1,NULL,?)",
                   ('[{"payment_id":"sim_abc-1","predicted_cause":"AUTH_TIMEOUT"}]',))
    assert a.get(api+"ledger?source=synthetic").json()["items"][0]["batch_id"]=="old"
    assert not b.get(api+"ledger?source=synthetic").json()["items"]
print("Passed isolated Settings, mode validation, credential storage, account separation, signature, sync, monitoring, disconnect and batch checks")

from app.workspace import evidence
from app.workspace.lab import sample
from datetime import datetime, timezone
_,features=next(sample(1,42))
payment=dict(attempt,method=features["payment_method"],**{k:features[k] for k in ("error_source","error_step","error_reason")})
when=datetime.fromtimestamp(attempt['created_at'],timezone.utc).isoformat()
binding=gateway.credentials('local:two@example.invalid','test')[0]
path=Path(tmp.name)/'evidence'/binding/'pay_one.json'
path.parent.mkdir(parents=True)
record=dict(payment_id="pay_one",amount_paise=50000,payment_time=when,as_of=when,source="isolated test",features=features)
path.write_text(json.dumps(record))
def review(scope):
    row=gateway.project(payment,order)
    evidence.enrich(scope,[row])
    return row
with patch.object(evidence,'infer',return_value=dict(diagnosis_status="ACCEPTED",diagnosis={"confidence":0.75,"predicted_cause":"AUTH_TIMEOUT"})) as stub:
    assert review('a'*64)["diagnosis_status"]=="BLOCKED"
    assert review(binding)["confidence"]==0.75
    assert review(binding)["selected_action"]=="STOP_RETRY"
    assert stub.call_count==1
    path.write_text(json.dumps(dict(record,amount_paise=42)))
    assert review(binding)["block_reasons"]==["INVALID_PAYMENT_EVIDENCE"]
    path.unlink()
    assert review(binding)["diagnosis_status"]=="BLOCKED"
print("Signed event delivery, tamper rejection, duplicate handling, disconnect and scoped evidence checks passed")
