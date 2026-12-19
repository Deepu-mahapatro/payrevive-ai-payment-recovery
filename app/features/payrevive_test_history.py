"""PayRevive Test-only history evidence. No raw customer identifiers stored."""
import os, hashlib, hmac, re
from app.workspace.store import database

def bank(value):
    value = str(value or '').strip().upper()
    return None if value in ('','UNKNOWN','NONE','N/A','NULL','__MISSING__') else value

def scope():
    uid=os.getenv('AUTOMATIC_TEST_WORKSPACE_ID','').strip()
    key=os.getenv('RAZORPAY_KEY_ID','')
    secret=os.getenv('RAZORPAY_KEY_SECRET','')
    if not uid or not key.startswith('rzp_test_') or not secret:
        return None
    from app.workspace import gateway
    if 'test' not in gateway.configured(uid):
        return None
    _, linked_key, linked_secret=gateway.credentials(uid,'test')
    if (key,secret)!=(linked_key,linked_secret):
        return None
    return uid,hashlib.sha256(key.encode()).hexdigest()

def owned_orders(sc):
    with database() as db:
        return {r[0] for r in db.execute(
            'SELECT order_id FROM checkout WHERE uid=?',(sc[0],)) if r[0]}

def remember(raw, pid, oid, paise, sc):
    if not sc or not oid or not pid or raw.get('id')!=pid or raw.get('order_id')!=oid:
        return False
    if raw.get('currency')!='INR' or raw.get('amount')!=paise or raw.get('status') not in ('captured','failed'):
        return False
    cid=raw.get('customer_id')
    digest=None
    if isinstance(cid,str) and re.fullmatch(r'cust_[a-zA-Z0-9]+',cid):
        digest=hmac.new(os.environ['RAZORPAY_KEY_SECRET'].encode(),
            ('payrevive-history-v2\0'+'\0'.join((*sc,cid))).encode(),'sha256').hexdigest()
    code=bank(raw.get('bank'))
    with database() as db:
        if not db.execute('SELECT 1 FROM checkout WHERE uid=? AND order_id=? AND amount=?',
                          (sc[0],oid,paise)).fetchone():
            return False
        db.execute("""CREATE TABLE IF NOT EXISTS test_evidence_v2(
            uid TEXT, account TEXT, oid TEXT, pid TEXT, bank TEXT, token TEXT,
            PRIMARY KEY(uid,account,oid,pid))""")
        db.execute("""INSERT INTO test_evidence_v2 VALUES(?,?,?,?,?,?)
            ON CONFLICT(uid,account,oid,pid) DO UPDATE SET
            bank=COALESCE(excluded.bank,bank),token=COALESCE(excluded.token,token)
            WHERE token IS NULL OR excluded.token IS NULL OR token=excluded.token""",
            (*sc,oid,pid,code,digest))
    return True

def capture(raw,saved_id,saved_amount):
    sc=scope()
    if sc:
        remember(raw,saved_id,raw.get('order_id'),saved_amount,sc)

def evidence(sc,ids):
    result={}
    with database() as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='test_evidence_v2'").fetchone():
            return result
        for i in range(0,len(ids),400):
            group=ids[i:i+400]
            query='SELECT oid,pid,bank,token FROM test_evidence_v2 WHERE uid=? AND account=? AND pid IN ('+','.join('?' for _ in group)+')'
            for oid,pid,b,c in db.execute(query,(*sc,*group)):
                result[oid,pid]=(bank(b),c)
    return result

async def load(session,target,*,refresh=False):
    from sqlalchemy import text
    from datetime import timedelta
    sc=scope()
    if not sc:
        return []
    owned=owned_orders(sc)
    if not owned:
        return []
    pid=target['payment_id']
    at=target['timestamp']
    rows=(await session.execute(text("""
        SELECT o.razorpay_order_id AS oid,p.razorpay_payment_id AS pid,
               p.bank,p.method,p.amount,p.razorpay_created_at AS ts,p.status
        FROM payments p JOIN orders o ON p.order_id=o.id
        WHERE o.razorpay_order_id=ANY(CAST(:owned AS text[]))
          AND p.currency='INR' AND p.amount>0 AND p.status IN ('failed','captured')
          AND ((p.razorpay_payment_id=:pid AND p.status='failed')
           OR (p.razorpay_payment_id<>:pid AND p.razorpay_created_at>=:since
              AND p.razorpay_created_at<:at))
        ORDER BY p.razorpay_created_at DESC
    """),dict(owned=list(owned),pid=pid,since=at-timedelta(days=30),at=at))).mappings().all()
    anchor=[r for r in rows if r['pid']==pid and r['oid'] in owned and r['ts']==at]
    if len(anchor)!=1:
        return []
    if refresh:
        from app.services.verified_test_recovery_service import require_test_mode,client
        from starlette.concurrency import run_in_threadpool
        require_test_mode()
        failures=0
        for r in rows[:50]:
            if r['oid'] not in owned: raise RuntimeError('Order scope mismatch')
            try:
                raw=await run_in_threadpool(client.payment.fetch,r['pid'])
                if not remember(raw,r['pid'],r['oid'],r['amount'],sc): failures+=1
            except Exception as exc:
                print('Fetch stopped:',type(exc).__name__)
                raise RuntimeError('Check linked Test credentials and gateway access') from None
        print('Test lookups',min(len(rows),50),'skipped',failures,'outside lookup limit',max(0,len(rows)-50))
    cache=evidence(sc,[r['pid'] for r in rows])
    def identity(r):
        b,c=cache.get((r['oid'],r['pid']),(None,None))
        local=bank(r['bank'])
        return (None if local and b and b!=local else local or b),c
    b,c=identity(anchor[0])
    merchant='test:'+sc[1]+':'+sc[0]
    target.update(bank_id=b,customer_id=c,merchant_id=merchant)
    events=[]
    for r in rows:
        if r['pid']==pid or r['oid'] not in owned or not at-timedelta(days=30)<=r['ts']<at: continue
        code,customer=identity(r)
        if r['ts']<at-timedelta(hours=1) and (not c or c!=customer): continue
        events.append(dict(payment_id=r['pid'],merchant_id=merchant,customer_id=customer,
            bank_id=code,payment_method=r['method'],amount=float(r['amount'])/100,currency='INR',
            timestamp=r['ts'],status=r['status'],error_step=None,error_source=None,error_reason=None))
    return events
