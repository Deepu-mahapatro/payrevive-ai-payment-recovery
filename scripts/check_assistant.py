"""Isolated tests for scoped ledger answers, Clerk token checks and history."""
import os, tempfile, json, time
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import patch
import jwt, httpx
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient
import base64
tmp=tempfile.TemporaryDirectory()
origin="http://127.0.0.1:8001"
os.environ.update(PAYREVIVE_STATE=tmp.name,PAYREVIVE_AUTH="clerk",DATABASE_URL="",CLERK_OWNER_ID="user_A",
                  CLERK_PUBLISHABLE_KEY="pk_test_" + base64.b64encode(b"clerk.example.invalid$").decode("ascii"),CLERK_ISSUER="",WORKSPACE_ORIGIN=origin,GROQ_API_KEY="dummy")
from app.web import app
from app.workspace import assistant,auth
from app.workspace.store import database
from app.workspace.history import build
private=rsa.generate_private_key(public_exponent=65537,key_size=2048)
def token(**kw):
    now=int(time.time())
    data=dict(sub="user_A",iss=auth.ISSUER,iat=now,exp=now+60,azp=origin,sid="sess_1")
    data.update(kw)
    return "Bearer "+jwt.encode(data,private,algorithm="RS256")
failed=dict(payment_id="pay_A",amount=50001,order_id="order_1",status="failed",method="upi",
    amount_due=0,order_status="paid",created_at="2026-01-01T10:00:00Z",diagnosis_status="BLOCKED",
    error_reason="timeout",selected_action="STOP_RETRY",verified_paise=0)
paid=dict(payment_id="pay_B",order_id="order_1",created_at="2026-01-01T10:01:00Z",method="upi",
    status="captured",amount=50001,captured=True,verified_paise=0,amount_due=0)
with database() as db:
    db.execute("insert into runs values('batch1','clerk:user_A','complete',2,2,1,NULL,?)",(json.dumps([failed,paid]),))
mock=SimpleNamespace(get_signing_key_from_jwt=lambda value:SimpleNamespace(key=private.public_key()))
with patch.object(auth,"clerk_keys",return_value=mock), TestClient(app,base_url=origin,headers={"Origin":origin}) as c:
    path="/workspace/assistant"
    q={"source":"synthetic","question":"Trace pay_A","batch":"batch1"}
    assert c.post(path,json=q).status_code==401
    for invalid in [dict(azp="https://invalid.example"),dict(iss="https://invalid.example"),dict(exp=0),dict(sts="pending")]:
        c.headers["Authorization"]=token(**invalid)
        assert c.get("/workspace/me").status_code==401
    c.headers["Authorization"]=token(sub="user_B")
    assert not c.get("/workspace/me").json()["owner"]
    assert c.post(path,json=q).status_code==404
    assert c.post(path,json=dict(q,source="stored")).status_code==403
    c.headers["Authorization"]=token()
    assert c.get("/workspace/me").json()["owner"]
    assert c.post(path,json=dict(q,batch="other")).status_code==404
    assert c.post(path,json=dict(q,amount=1)).status_code==422
    assert c.post(path,json=dict(q,question="sk_test_placeholder")).status_code==422
    assert c.post(path,json=q,headers={"origin":"https://wrong.invalid"}).status_code==403
    a=c.post(path,json=q).json()["answer"]
    assert all(k in a for k in ("₹500.01","pay_B captured","stop retry","Verified recovery ₹0")),a
    assert assistant.money(10000000)=="₹1,00,000"
    async def mock_post(self,url,headers,json):
        assert url=="https://api.groq.com/openai/v1/chat/completions"
        assert all(x not in str(json) for x in ("pay_A","order_1","50001","example.org","user_A"))
        assert json["tools"][0]["function"]["name"]=="read_ledger"
        call={"function":{"name":"read_ledger","arguments":'{"intent":"flow","method":"all","amount":999}'}}
        return httpx.Response(200,request=httpx.Request("POST",url),json={"choices":[{"message":{"tool_calls":[call]}}]})
    with patch.object(httpx.AsyncClient,"post",mock_post):
        result=c.post(path,json=dict(q,groq=True,question="Trace pay_A for abc@example.org")).json()
        assert "Groq +" in result["engine"] and "999" not in result["answer"] and "₹500.01" in result["answer"]
    with patch.object(assistant,"plan",side_effect=httpx.ReadTimeout("slow")):
        result=c.post(path,json=dict(q,groq=True)).json()
        assert "Local" in result["engine"] and "₹500.01" in result["answer"]
print("Clerk JWT, owner isolation, batch scope, exact values, masked model input and fallback passed")
when=datetime(2026,1,31,19,tzinfo=timezone.utc)
p=dict(id="pay_one",bank="b",customer_ref="c",method="upi",status="captured",created_at=(when-timedelta(minutes=30)).isoformat(),known_at=(when-timedelta(minutes=29)).isoformat())
item=dict(payment_id="pay_A",as_of=when.isoformat(),maintenance=False,
    contract=dict(version="calendar-v1",confirmed=True,timezone="Asia/Kolkata",week_start="Monday",upper_paise=[100,200,300,400]),
    history=dict(complete_since=(when-timedelta(days=31)).isoformat(),bank="b",customer_ref="c",attempts=[p,dict(p,id="pay_two",status="failed")]))
known=dict(payment_method="upi",error_step="payment_initiation",error_source="gateway",error_reason="timeout")
f=build(item,when,210,known)
assert len(f)==14 and f["hour_of_day"]==0 and not f["is_month_end"] and f["bank_success_rate_1h"]==0.5 and f["customer_failure_count_7d"]==1
for attempts in [[p,p],[],[dict(p,known_at=when.isoformat())],[dict(p,id="pay_A")]]:
    item["history"]["attempts"]=attempts
    try:build(item,when,210,known)
    except ValueError:continue
    raise AssertionError("Invalid evidence accepted")
print("Point-in-time history, duplicate prevention and date conversion passed")
