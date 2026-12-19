"""Standalone regression on disposable loopback PostgreSQL with mocked gateway I/O."""
import asyncio
import os
import re
import tempfile
import time
from pathlib import Path
from unittest.mock import patch, AsyncMock
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine


async def run():
    uid, oid, pid, rid = "local:demo", "order_fixture", "pay_failed", "pay_card"
    schema = "receipt_" + uuid4().hex
    engine = create_async_engine("postgresql+asyncpg://test:test@127.0.0.1:5455/postgres",
                                 connect_args={"server_settings":{"search_path":schema}})
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.execute(text(f"CREATE SCHEMA {schema}"))
    try:
        async with engine.begin() as conn:
            for sql in [
                "CREATE TABLE payments (id INT, razorpay_payment_id varchar PRIMARY KEY)",
                "INSERT INTO payments VALUES (1,'pay_failed'), (2,'pay_second')",
                "CREATE TABLE predictions (payment_id INT,predicted_cause text, confidence float8,model_version text,created_at timestamptz)",
                "INSERT INTO predictions VALUES (1,'BANK_DOWNTIME',0.91,'2.0.0',NOW())",
            ]:
                await conn.execute(text(sql))
            for prefix in ("f020", "a710c0de0001", "a710c0de0002"):
                migration = next(Path("alembic/versions").glob(prefix+"*.py")).read_text()
                for sql in re.findall(r'op.execute\("""(.*?)"""\)', migration, re.S):
                    await conn.exec_driver_sql(sql)
        from app.db import session
        session.AsyncSessionLocal = factory
        from app.recovery.automatic import checkout_flow as flow, orchestrator, execution, summary, dashboard
        from app.workspace import store, gateway
        store.initialize()
        with store.database() as db:
            db.execute("INSERT INTO checkout VALUES(?,?,?,?)",(oid,uid,5000,time.time()))
        failed = dict(id=pid, order_id=oid, amount=5000, status="failed", currency="INR", method="netbanking")
        order = dict(id=oid, amount=5000, amount_due=5000, amount_paid=0, status="attempted", currency="INR")
        captured = dict(id=rid, order_id=oid, amount=5000, amount_refunded=0, status="captured",
                        currency="INR", method="card", captured=True, created_at=int(time.time())+1)
        with (patch.object(gateway,"configured",return_value=["test"]),
              patch.object(gateway,"credentials",return_value=(None,*flow.client.auth)),
              patch.object(flow.client.payment,"fetch",side_effect={pid:failed,rid:captured}.__getitem__),
              patch.object(flow.client.order,"fetch",return_value=order),
              patch.object(flow.client.order,"payments",return_value={"count":2,"items":[failed,captured]}),
              patch("app.services.razorpay_service.get_order_payments_async",new=AsyncMock())):
            await check_history(factory, uid, oid, pid)
            case = await orchestrator.prepare_recovery(payment_id=pid,workspace_id=uid,authorized_order_id=oid)
            assert case["selected_action"]=="REQUEST_ALTERNATIVE_METHOD"
            result = await execution.execute_checkout(case["id"],uid)
            assert result["status"]=="AWAITING_CUSTOMER"
            async def rejected(owner):
                try:
                    await flow.reconcile(owner,pid)
                except HTTPException as exc:
                    assert exc.status_code==409
                    return
                raise AssertionError("Invalid recovery accepted")
            await rejected(uid)
            order.update(status="paid", amount_paid=5000, amount_due=0)
            await rejected("local:other")
            await rejected(uid)
            captured["created_at"]=int(time.time())+1
            captured["notes"]=result["checkout"]["notes"]
            for key, value in [("method","netbanking"),("amount_refunded",5),("amount",500),("order_id","order_other")]:
                with patch.dict(captured,{key:value}):
                    await rejected(uid)
            assert (await summary.get_recovery_summary(uid))["verified_count"]==0
            with patch.object(flow.AutomaticPosteriorRepository,"apply_verified_reward",new=AsyncMock(return_value=None)):
                await rejected(uid)
            assert (await summary.get_recovery_summary(uid))["verified_count"]==0
            results=await asyncio.gather(flow.reconcile(uid,pid),flow.reconcile(uid,pid))
            assert sum(bool(item.get("duplicate")) for item in results)==1
            assert (await flow.reconcile(uid,pid))["duplicate"]
            assert (await summary.get_recovery_summary(uid))["recovered_amount_paise"]==5000
            assert (await summary.get_recovery_summary("local:other"))["verified_count"]==0
            rows=await dashboard.enrich_test_records([dict(payment_id=pid,order_id=oid,status="failed")],uid)
            assert rows[0]["verified_paise"]==5000
            assert rows[0]["verified_test_recovery"]["posterior_updated"]
            async with factory.begin() as db:
                assert (await db.execute(text("SELECT alpha,beta,update_count FROM automatic_test_posteriors"))).one()==(2,1,1)
                await db.execute(text("""INSERT INTO verified_test_recoveries
                    (original_payment_id,razorpay_order_id,repayment_payment_id,authorized_by,outstanding_amount_paise,
                     recovered_amount_paise,status,outcome_verified,attribution_verified,verified_at,verification_evidence)
                    VALUES ('pay_second','order_second','pay_other','local:demo',10000,10000,'VERIFIED',true,true,NOW(),'{}')"""))
                await db.execute(text("""INSERT INTO automatic_test_recoveries
                    (original_payment_id,razorpay_order_id,workspace_id,predicted_cause,confidence,
                    context_key,selected_action,policy_version,status,outstanding_amount_paise)
                    VALUES ('pay_second','order_second','local:demo','PERMANENT_DECLINE',0.74,
                    'fixture','MANUAL_REVIEW','test-recovery-1.0','MANUAL_REVIEW',10000)"""))
            manual = (await dashboard.enrich_test_records([dict(payment_id="pay_second",order_id="order_second",status="failed")],uid))[0]
            assert manual["verified_paise"]==10000
            assert manual["verified_test_recovery"]["reward"] is None
            assert "74.00%" in manual["automatic_case"]["reason"]
            with store.database() as db:
                db.execute("INSERT INTO checkout VALUES(?,?,?,?)",("order_second",uid,10000,time.time()))
            from scripts import check_automatic_flow
            await check_automatic_flow.main()
            totals=await summary.get_recovery_summary(uid)
            assert totals["verified_count"]==2 and totals["recovered_amount_paise"]==15000
            print("PASS Test checkout, owner isolation, capture checks, rollback, concurrent replay, one posterior update and combined totals")
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA {schema} CASCADE"))
        await engine.dispose()


async def check_history(factory, uid, oid, pid):
    from app.features import payrevive_test_history as history
    from app.features.feature_engineering_v2 import build_features_v2
    from app.features.feature_contract_v2 import REQUIRED_EVENT_COLUMNS, RAW_FEATURES_V2
    from app.services.diagnosis_adapter_v2 import diagnose_for_repository_v2
    import pandas as pd

    async with factory.begin() as db:
        for sql in (
            "CREATE TABLE orders (id int, razorpay_order_id text)",
            "INSERT INTO orders VALUES (1,'order_fixture'),(2,'order_unowned')",
            """ALTER TABLE payments ADD COLUMN order_id int DEFAULT 1, ADD COLUMN bank text DEFAULT 'HDFC',
            ADD COLUMN amount int DEFAULT 5000, ADD COLUMN currency text DEFAULT 'INR',
            ADD COLUMN method text DEFAULT 'netbanking', ADD COLUMN status text DEFAULT 'failed',
            ADD COLUMN razorpay_created_at timestamptz DEFAULT NOW()""",
            "UPDATE payments SET status='captured', razorpay_created_at=NOW()-interval '10 minutes' WHERE id=2",
            """INSERT INTO payments(id,razorpay_payment_id,order_id,razorpay_created_at)
               VALUES (3,'pay_other_workspace',2,NOW()-interval '1 minute'),(4,'pay_future',1,NOW()+interval '1 minute')""",
        ):
            await db.execute(text(sql))
        ts = await db.scalar(text("SELECT razorpay_created_at FROM payments WHERE id=1"))
        for customer in (None, "cust_example"):
            if customer:
                for key in (pid, "pay_second"):
                    assert history.remember(dict(id=key,order_id=oid,amount=5000,currency="INR",
                        status="failed" if key==pid else "captured",customer_id=customer),key,oid,5000,history.scope())
            target=dict(payment_id=pid,timestamp=ts,amount=50.,currency="INR",payment_method="netbanking",
                        status="failed",error_source="bank",error_step="payment_authorization",error_reason="payment_failed")
            events=await history.load(db,target)
            assert len(events)==1 and events[0]["payment_id"]=="pay_second"
            frame=build_features_v2(events=pd.DataFrame(events,columns=REQUIRED_EVENT_COLUMNS),
                                    targets=pd.DataFrame([target],columns=REQUIRED_EVENT_COLUMNS))
            features={k:None if pd.isna(v) else v for k,v in frame.iloc[0].to_dict().items() if k in RAW_FEATURES_V2}
            assert features["bank_success_rate_1h"]==1 and features["method_history_count_1h"]==1
            result=diagnose_for_repository_v2(payment_id=pid,features=features)
            assert result["compatibility"]["available_feature_count"]==(21 if customer else 19)
            assert result["diagnosis"]["explanation_status"]=="AVAILABLE"
    print("PASS isolated history, temporal filtering, 19/21 and 21/21 V2 estimates and SHAP")


if __name__=="__main__":
    with tempfile.TemporaryDirectory() as state:
        os.environ.update(PAYREVIVE_STATE=state, PAYREVIVE_KEY_DIR=state, AUTOMATIC_TEST_WORKSPACE_ID="local:demo",
                          AUTOMATIC_TEST_RECOVERY_ENABLED="true", RAZORPAY_KEY_ID="rzp_test_fixture",
                          RAZORPAY_KEY_SECRET="fixture-only", DATABASE_URL="postgresql+asyncpg://test:test@127.0.0.1:5455/postgres")
        asyncio.run(run())
