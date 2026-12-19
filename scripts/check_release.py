"""Release regression. Isolated temporary merchant, fake gateway, original fitted model."""
import json
import os
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

tmp=tempfile.TemporaryDirectory()
origin="http://127.0.0.1:8001"
os.environ.update(PAYREVIVE_AUTH="local",DATABASE_URL="",WORKSPACE_ORIGIN=origin,
                  PAYREVIVE_STATE=tmp.name,PAYREVIVE_KEY_DIR=tmp.name,GROQ_API_KEY="")
from app.web import app
from app.workspace import gateway
from app.workspace.ledger import normalize
from app.workspace.history import observed
from app.workspace.store import database

base=dict(outcome_id="o",payment_id="p",outcome_source="DATABASE",outcome_status="SUCCESS",
          execution_performed=True,execution_authorized=True,attribution_verified=True,
          outcome_verified=True,simulation_only=False,recovered_amount_paise=50001)
assert sum(r["verified_paise"] for r in normalize([base,base]))==50001
for field in ["execution_performed","execution_authorized","attribution_verified","outcome_verified","simulation_only"]:
    assert normalize([dict(base,**{field:not base[field]})])[0]["verified_paise"]==0
for status in ("SIMULATED_SUCCESS","BLOCKED","STOPPED","FAILED"):
    assert normalize([dict(base,outcome_status=status)])[0]["verified_paise"]==0
print("Verified revenue, duplicate payment, simulation and five verification gates passed")

t=datetime(2026,1,31,21,tzinfo=timezone.utc)
ts=t.isoformat()
payment=dict(id="pay_sample",status="failed",created_at=int(t.timestamp()),amount=50000,method="netbanking",
             error_source="bank",error_step="payment_authorization",error_reason="payment_failed",
             currency="INR",captured=False,bank="B",customer_id="test_private")
prior=dict(created_at=(t-timedelta(minutes=10)).isoformat(),known_at=(t-timedelta(minutes=8)).isoformat(),
           id="pay_old",method="netbanking",bank="B",customer_ref="A",status="captured")
ident=dict(_customer="A",_bank="B")
f,n=observed(t,50000,dict(payment_method="netbanking"),ident,
    [dict(prior,**ident,_seen=t.timestamp()-100),dict(prior,**ident,_seen=t.timestamp(),status="failed")])
assert n==dict(bank=1,method=1,customer=1) and f["bank_success_rate_1h"]==1
assert f["hour_of_day"]==2 and not f["is_month_end"]
async def mock(mode,key,secret,path,body=None):
    assert mode=="test" and path.startswith("payments?") and not body
    return dict(items=[payment])
api="/workspace/"
with patch.object(gateway,"call",mock), TestClient(app,base_url=origin,client=("127.0.0.1",1234),headers={"Origin":origin}) as c:
    assert c.post(api+"signup",json=dict(email="demo@example.invalid",password="temporary-local-example")).is_success
    assert c.put(api+"connections/test",json=dict(key="rzp_test_isolated",secret="temporary-secret")).is_success
    def get():
        r=c.get(api+"ledger?source=test")
        assert r.is_success and "test_private" not in r.text and "_customer" not in r.text,r.text
        return r.json()["items"][0]
    row=get()
    assert row["compatibility"]["unknown_categories"]=={"error_source":"bank"},row
    assert row["compatibility"]["available_feature_count"]==7
    data=dict(payment_id=payment["id"],inputs=dict(amount_bucket="small",bank_failure_count_1h=0,
        bank_success_rate_1h=1.,method_success_rate_1h=1.,customer_success_rate_30d=1.,
        customer_failure_count_7d=0,is_maintenance_window=False))
    preview=c.post(api+"scenario",json=data)
    assert preview.is_success and preview.json()["result"]["diagnosis_status"]=="BLOCKED",preview.text
    for change in ({"bank_failure_count_1h":10},{"customer_failure_count_7d":1},{"bank_success_rate_1h":0.8}):
        assert c.post(api+"scenario",json=dict(data,inputs={**data["inputs"],**change})).status_code==422
    payment.update(error_source="customer",error_step="payment_authentication",error_reason="payment_cancelled")
    preview=c.post(api+"scenario",json=data)
    assert preview.is_success and preview.json()["result"]["diagnosis"],preview.text
    assert get()["diagnosis_status"]=="BLOCKED"
    bad=c.post(api+"scenario",json=dict(data,inputs=dict(data["inputs"],error_source="bank")))
    assert bad.status_code==422
    binding=gateway.credentials("local:demo@example.invalid","test")[0]
    file=Path(tmp.name)/"evidence"/binding/"history.json"
    file.parent.mkdir(parents=True)
    item=dict(payment_time=ts,amount_paise=50000,bank="B",customer_ref="A",maintenance=False,maintenance_known_at=ts)
    export=dict(source="isolated test data",contract=dict(version="calendar-v1",timezone="Asia/Kolkata",
        confirmed=True,week_start="Monday",upper_paise=[10000,50000,100000,500000]),
        payments={"pay_sample":item},complete_since=(t-timedelta(days=31)).isoformat(),complete_through=ts,
        attempts=[prior,dict(prior,id="pay_late",status="failed",known_at=ts)])
    file.write_text(json.dumps(export))
    r=get()
    assert len(r["features"])==14 and r["features"]["bank_success_rate_1h"]==1 and r.get("predicted_cause"),r
    assert r["read_only_review"] and not r["execution_performed"] and not r["verified_paise"]
    print("Test history 14/14, real inference",r["predicted_cause"],"and unsupported bank category checks passed")
    with patch.object(gateway,"call",side_effect=AssertionError("Unexpected gateway access")):
        resp=c.post(api+"assistant",json=dict(source="test",page="insights",payment="pay_sample",question="Explain SHAP"),
                    headers={"Accept":"application/x-ndjson"})
        parts=[json.loads(s) for s in resp.text.splitlines()]
        assert "SHAP" in resp.text and len(parts)>3,resp.text
    file.write_text(json.dumps(dict(export,attempts=[])))
    assert get()["block_reasons"]==["INVALID_PAYMENT_EVIDENCE"]
    print("Read-only chat snapshot, streaming and missing history rejection passed")
