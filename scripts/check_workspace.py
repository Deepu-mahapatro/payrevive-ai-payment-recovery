"""Run with python -m scripts.check_workspace [--model]. No gateway or external database."""
import ast
import os
import sys
import sqlite3
import tempfile
from pathlib import Path

temp = tempfile.TemporaryDirectory()
os.environ.update(PAYREVIVE_AUTH="local",PAYREVIVE_STATE=temp.name,DATABASE_URL="",LIVE_READONLY_DATABASE_URL="",
                  WORKSPACE_ORIGIN="http://127.0.0.1:8001",CLERK_PUBLISHABLE_KEY="",CLERK_ISSUER="",CLERK_OWNER_ID="")
from fastapi.testclient import TestClient
from app.web import app, PAGES
from app.workspace.ledger import QUERY,normalize
from app.workspace.store import ROOT

def client():
    return TestClient(app,base_url=os.environ["WORKSPACE_ORIGIN"],client=("127.0.0.1",5044))

with client() as c:
    assert len(PAGES)==12
    for path in [*PAGES,'/','/css/index.css','/css/workspace.css','/js/workspace.js','/js/metrics.js','/health']:
        assert c.get(path).status_code==200,path
    print("12 pages, home route, health and assets served")
    assert c.get('/workspace/me').status_code==401
    creds=dict(username='Deepu', email='owner@example.invalid',password='test-only-password')
    assert c.post('/workspace/signup',json=creds,headers={'Origin':'https://other.invalid'}).status_code==403
    assert c.post('/workspace/signup',json=creds).status_code==200
    assert c.get('/workspace/me').json()['owner']
    assert c.get('/workspace/me').json()['name']=='Deepu'
    assert c.post('/workspace/automatic-recovery/reconcile',json={'original_payment_id':'pay_missing'}).status_code==403
    assert c.put('/workspace/preferences',json=dict(name='Owner',source='synthetic',zone='UTC')).status_code==200
    assert c.get('/workspace/ledger?source=synthetic').json()=={'items':[]}
    assert c.get('/workspace/evaluation').json()[0]['Calibrated Prediction']
    assert c.post('/workspace/runs',json=dict(size=0,seed=1,rupees=1)).status_code==422
    assert c.post('/workspace/order',json=dict(paise=100)).status_code==403
    assert c.post('/workspace/logout').status_code==200
    assert c.get('/workspace/me').status_code==401
    assert c.post('/workspace/signin',json=creds).status_code==200
    assert c.get('/workspace/me').json()['zone']=='UTC'
    if '--model' in sys.argv:
        assert c.post('/workspace/runs',json=dict(size=1,seed=42,rupees=500)).status_code==202
        job=c.get('/workspace/runs').json()
        if job['state']!='complete':
            sys.exit('Model check failed. '+str(job.get('error') or job['state']))
        row=c.get('/workspace/ledger?source=synthetic').json()['items'][0]
        assert row['predicted_cause'] and row['verified_paise']==0 and not row['execution_performed'],row
        print('Model produced',row['predicted_cause'],row['selected_action'],row['outcome_status'])
    with client() as b:
        assert b.post('/workspace/signup',json=dict(creds,email='member@example.invalid')).status_code==200
        assert not b.get('/workspace/me').json()['owner']
        assert b.get('/workspace/me').json()['zone']=='Asia/Kolkata'
        assert b.get('/workspace/ledger?source=stored').status_code==403
        assert b.get('/workspace/ledger?source=synthetic').json()=={'items':[]}
        assert b.get('/workspace/runs').json()=={}
    print('Account lifecycle, permissions, preferences, evaluation and validation passed')

db=sqlite3.connect(':memory:')
db.row_factory=sqlite3.Row
for file in (ROOT/'app/db/models').glob('*.py'):
    for cls in ast.parse(file.read_text(encoding='utf-8-sig')).body:
        if not isinstance(cls,ast.ClassDef):continue
        fields=[f.target.id for f in cls.body if isinstance(f,ast.AnnAssign) and isinstance(f.value,ast.Call) and getattr(f.value.func,'id','')=='mapped_column']
        for item in cls.body:
            if isinstance(item,ast.Assign) and getattr(item.targets[0],'id','')=='__tablename__':
                db.execute('CREATE TABLE '+item.value.value+' ('+','.join(fields)+')')
db.executescript("""
INSERT INTO orders(id,razorpay_order_id,amount_due,status) VALUES(1,'order_A',0,'paid');
INSERT INTO payments(id,order_id,razorpay_payment_id,amount,currency,status) VALUES(1,1,'pay_A',50000,'INR','failed'),(2,1,'pay_B',50000,'INR','captured');
INSERT INTO predictions(id,payment_id,diagnosis_status) VALUES(1,1,'BLOCKED');
INSERT INTO recovery_decisions(id,payment_id,prediction_id,selected_action) VALUES(1,1,1,'STOP_RETRY');
INSERT INTO recovery_executions(id,payment_id,decision_id,execution_status) VALUES(1,1,1,'STOPPED');
INSERT INTO recovery_outcomes(id,payment_id,execution_id,decision_id,outcome_status) VALUES(1,1,1,1,'STOPPED');
INSERT INTO recovery_feedback(outcome_id,reward) VALUES(1,NULL);
""")
records=normalize(db.execute(QUERY))
assert len(records)==2 and records[0]['outcome_status']=='STOPPED' and records[1]['diagnosis_status'] is None
assert all(row['verified_paise']==0 for row in records)
print('Ledger SQL passed with isolated SQLite tables derived from ORM column names')
