"""Automatic Test checkout. A verified manual payment is never an automatic reward."""
import hashlib, hmac, os
from fastapi import HTTPException
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool
from app.db.session import AsyncSessionLocal
from app.features.payrevive_test_history import scope, owned_orders
from app.recovery.automatic.config import require_automatic_test_mode
from app.recovery.automatic.policy import eligible_actions, RecoveryContext
from app.recovery.automatic.repository import AutomaticRecoveryRepository
from app.recovery.automatic.reward import calculate_reward
from app.recovery.automatic.posterior_repository import AutomaticPosteriorRepository
from app.services.verified_test_recovery_service import require_test_mode, client
from app.services.razorpay_service import verify_payment_async
from app.schemas.payment import PaymentVerifyRequest

def require(ok, reason):
    if not ok: raise HTTPException(409,reason)

def check_scope(row,uid):
    require_automatic_test_mode()
    require_test_mode()
    sc=scope()
    require(sc and sc[0]==uid and row['workspace_id']==uid and row['environment']=='TEST'
            and row['razorpay_order_id'] in owned_orders(sc),'Linked Test order required')
    ctx=RecoveryContext(environment='TEST',payment_status='failed',order_status='attempted',
        currency='INR',outstanding_amount_paise=row['outstanding_amount_paise'],
        predicted_cause=row['predicted_cause'],confidence=float(row['confidence']),
        workspace_authorized=True,automatic_test_enabled=True,attempt_count=0)
    require(row['attempt_count']==1 and row['selected_action'] in
            ('REQUEST_REAUTHENTICATION','REQUEST_ALTERNATIVE_METHOD') and
            row['selected_action'] in eligible_actions(ctx),'Ineligible Test decision')

def tag(row):
    msg='|'.join(str(row[k]) for k in ('id','workspace_id','original_payment_id','razorpay_order_id','selected_action'))
    return hmac.new(os.environ['RAZORPAY_KEY_SECRET'].encode(),('payrevive-auto-v1|'+msg).encode(),hashlib.sha256).hexdigest()

async def no_manual(session,row):
    existing=await session.scalar(text("""
        SELECT 1 FROM verified_test_recoveries WHERE environment='TEST'
        AND (razorpay_order_id=:oid OR original_payment_id=:pid) LIMIT 1
    """),dict(oid=row['razorpay_order_id'],pid=row['original_payment_id']))
    require(not existing,'Existing manual or legacy authorization. Review separately.')

async def inspect_order(row):
    pid,oid=row['original_payment_id'],row['razorpay_order_id']
    p=await run_in_threadpool(client.payment.fetch,pid)
    o=await run_in_threadpool(client.order.fetch,oid)
    require(p.get('id')==pid and p.get('status')=='failed' and p.get('order_id')==o.get('id')==oid
            and p.get('currency')==o.get('currency')=='INR'
            and p.get('amount')==o.get('amount')==row['outstanding_amount_paise'],'Original payment or order mismatch')
    return p,o

async def options(row,uid):
    check_scope(row,uid)
    async with AsyncSessionLocal() as session:
        await no_manual(session,row)
        await session.execute(text("SELECT repayment_payment_id,posterior_updated,attribution_verified,outcome_verified,reward,recovered_amount_paise FROM automatic_test_recoveries LIMIT 0"))
        await session.execute(text("SELECT workspace_id,environment,context_key,action,alpha,beta,update_count,updated_at FROM automatic_test_posteriors LIMIT 0"))
    _,o=await inspect_order(row)
    require(o.get('amount_due')==row['outstanding_amount_paise'] and o.get('amount_paid')==0
            and o.get('status') in ('created','attempted'),'Order already settled or changed')
    return dict(key=client.auth[0],order_id=o['id'],amount=o['amount_due'],currency='INR',
                notes={'payrevive_test_action':tag(row)})

def validate_result(row,orig,order,payment,rid):
    amt=row['outstanding_amount_paise']
    notes=payment.get('notes') or {}
    require(isinstance(notes,dict) and notes.get('payrevive_test_action')==tag(row),
            'No matching automatic checkout marker. Do not pay again.')
    require(rid!=row['original_payment_id'] and payment.get('id')==rid
            and payment.get('order_id')==row['razorpay_order_id']
            and payment.get('amount')==amt and payment.get('currency')=='INR'
            and payment.get('status')=='captured' and payment.get('captured') is True
            and payment.get('amount_refunded')==0
            and payment.get('created_at',0)>=row['updated_at'].timestamp()
            and order.get('status')=='paid' and order.get('amount_due')==0
            and order.get('amount_paid')==amt,'Capture or settlement unconfirmed. Do not pay again.')
    if row['selected_action']=='REQUEST_ALTERNATIVE_METHOD':
        require(orig.get('method') and payment.get('method') and orig['method']!=payment['method'],
                'Original payment method used. No alternative-method credit.')
    else:
        require(orig.get('method') and orig['method']==payment.get('method'),
                'Method changed. No reauthentication credit.')

async def finish(session,row,rid,uid,method="RAZORPAY_SIGNATURE_AND_FETCH"):
    amt=row['outstanding_amount_paise']
    reward=calculate_reward(environment='TEST',outcome_verified=True,attribution_verified=True,
        recovered_amount_paise=amt,outstanding_amount_paise=amt)
    require(reward==1,'Full verified Test recovery required')
    import json
    evidence=json.dumps(dict(environment='TEST', original_payment_id=row['original_payment_id'],
        repayment_payment_id=rid, order_id=row['razorpay_order_id'], selected_action=row['selected_action'],
        amount_paise=int(amt),currency='INR',captured=True,amount_due=0,order_status='paid',
        verification_method=method,automatic_marker_verified=True))
    claimed=await session.scalar(text("""
        UPDATE automatic_test_recoveries SET status='VERIFIED',
        recovered_amount_paise=outstanding_amount_paise,repayment_payment_id=:rid,
        outcome_verified=TRUE,attribution_verified=TRUE,reward=:reward,updated_at=NOW(),
        verified_at=NOW(),verification_evidence=CAST(:evidence AS jsonb)
        WHERE id=CAST(:id AS uuid) AND workspace_id=:uid AND environment='TEST'
          AND status='AWAITING_CUSTOMER' AND attempt_count=1 AND posterior_updated=FALSE
          AND NOT EXISTS (SELECT 1 FROM automatic_test_recoveries WHERE repayment_payment_id=:rid)
          AND NOT EXISTS (SELECT 1 FROM verified_test_recoveries WHERE repayment_payment_id=:rid)
        RETURNING id
    """),dict(id=str(row['id']),uid=uid,rid=rid,reward=reward,evidence=evidence))
    require(claimed,'Case changed or repayment already credited')
    learned=await AutomaticPosteriorRepository(session).apply_verified_reward(claimed,uid)
    require(learned,'Test posterior update failed')
    return dict(status='VERIFIED',recovered_amount_paise=amt,posterior_updated=True)

async def handle(uid,data,verify=False):
    pid=str(data.get('original_payment_id',''))
    require(pid.startswith('pay_') and len(pid)<100,'Original payment required')
    async with AsyncSessionLocal() as db:
        row=await AutomaticRecoveryRepository(db).get(pid,uid)
    require(row,'Automatic case missing')
    check_scope(row,uid)
    if not verify:
        require(row['status']=='AWAITING_CUSTOMER' and data.get('confirm') is True,'Confirmation required')
        return await options(row,uid)
    try:
        body=PaymentVerifyRequest.model_validate({k:data.get(k) for k in
            ('razorpay_payment_id','razorpay_order_id','razorpay_signature')})
    except ValueError: raise HTTPException(422,'Invalid checkout response') from None
    rid=body.razorpay_payment_id
    require(body.razorpay_order_id==row['razorpay_order_id'] and rid!=pid,'Wrong checkout')
    if row['status']=='VERIFIED' and row['repayment_payment_id']==rid:
        return {'status':'VERIFIED','duplicate':True}
    require(row['status']=='AWAITING_CUSTOMER','Case unavailable')
    async with AsyncSessionLocal() as db:
        await verify_payment_async(db,body,row['razorpay_order_id'])
    orig,order=await inspect_order(row)
    repayment=await run_in_threadpool(client.payment.fetch,rid)
    validate_result(row,orig,order,repayment,rid)
    return await settle(row, rid, uid, "RAZORPAY_SIGNATURE_AND_FETCH")


async def settle(row, rid, uid, method):
    # A checkout callback and a receipt recheck can arrive concurrently.
    async with AsyncSessionLocal() as db, db.begin():
        await db.execute(text("SELECT pg_advisory_xact_lock(hashtext(:oid))"),
                         {"oid": row["razorpay_order_id"]})
        current = await AutomaticRecoveryRepository(db).get(row["original_payment_id"], uid)
        require(current and current["id"] == row["id"], "Case changed")
        if current["status"] == "VERIFIED":
            require(current["repayment_payment_id"] == rid, "Different receipt recorded")
            return {"status": "VERIFIED", "duplicate": True}
        require(current == row, "Case changed. Recheck the receipt.")
        check_scope(current, uid)
        await no_manual(db, current)
        return await finish(db, current, rid, uid, method)


async def reconcile(uid, pid):
    """Recover a lost callback from authenticated Test API reads only."""
    require(isinstance(pid, str) and pid.startswith("pay_") and len(pid)<100,
            "Original payment required")
    async with AsyncSessionLocal() as db:
        row = await AutomaticRecoveryRepository(db).get(pid, uid)
        require(row, "Automatic case missing")
        check_scope(row, uid)
        if row["status"] == "VERIFIED":
            return {"status":"VERIFIED", "duplicate":True}
        require(row["status"] == "AWAITING_CUSTOMER", "Case unavailable")
        await no_manual(db, row)
    original, order = await inspect_order(row)
    require(order.get("status") == "paid" and order.get("amount_due") == 0,
            "No settled receipt yet. Refresh the order before taking any action.")
    collection = await run_in_threadpool(client.order.payments, row["razorpay_order_id"])
    items = collection.get("items")
    require(isinstance(items, list) and collection.get("count") == len(items),
            "Incomplete order history")
    captures = [p.get("id") for p in items if p.get("status") == "captured"]
    require(len(captures)==1 and isinstance(captures[0],str) and captures[0].startswith("pay_"),
            "A unique captured payment is required")
    rid = captures[0]
    payment = await run_in_threadpool(client.payment.fetch, rid)
    validate_result(row, original, order, payment, rid)
    from app.services.razorpay_service import get_order_payments_async
    async with AsyncSessionLocal() as db:
        await get_order_payments_async(db, row["razorpay_order_id"])
    return await settle(row, rid, uid, "RAZORPAY_TEST_ORDER_API_AND_ACTION_MARKER")
