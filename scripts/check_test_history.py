"""Test history preview. No payment changes or prediction writes."""
import asyncio,sys
from datetime import timedelta
from dotenv import load_dotenv
load_dotenv('.env')
from app.db.session import AsyncSessionLocal,close_database_connection
from app.features.database_features_v2 import Payment,select,payment_to_event,extract_database_features_v2
from app.features.payrevive_test_history import load
from sqlalchemy import text

async def main(pid):
    try:
        async with AsyncSessionLocal() as session:
            await session.execute(text('SET TRANSACTION READ ONLY'))
            p=(await session.execute(select(Payment).where(Payment.razorpay_payment_id==pid))).scalar_one()
            target=payment_to_event(p)
            events=await load(session,target,refresh='--sync-test' in sys.argv)
            if not target['merchant_id']: sys.exit('Check linked Test owner, order and key in Settings.')
            recent=[r for r in events if r['timestamp']>=target['timestamp']-timedelta(hours=1)]
            print('Target bank available',bool(target['bank_id']),'Customer token available',bool(target['customer_id']))
            print('Earlier hour',len(recent),'No usable bank',sum(not r['bank_id'] for r in recent),
                  'Matching bank',sum(bool(r['bank_id']) and r['bank_id']==target['bank_id'] for r in recent))
            f=await extract_database_features_v2(session,payment_id=pid)
            for k,v in f.items():
                if any(s in k for s in ('history_count','success_rate','failure_count')): print(k,v)
            print('Preview',sum(v is not None for v in f.values()),'/',len(f))
            row=(await session.execute(text("""SELECT pr.input_features,pr.predicted_cause,pr.confidence
                FROM predictions pr JOIN payments p ON p.id=pr.payment_id
                WHERE p.razorpay_payment_id=:pid AND pr.model_version='2.0.0'
                ORDER BY pr.created_at DESC LIMIT 1"""),{'pid':pid})).mappings().first()
            if row:
                import json
                old=row['input_features']
                if isinstance(old,str): old=json.loads(old)
                print('Stored prediction',row['predicted_cause'],row['confidence'])
                print('Changed inputs', [k for k in f if (old or {}).get(k)!=f[k]])
            if '--predict' in sys.argv:
                from app.ml.diagnosis_v2 import diagnose_v2
                result=diagnose_v2(pid,f,include_shap=False)
                print('Preview only',result.get('predicted_cause'),result.get('confidence'))
    finally:
        await close_database_connection()
if __name__=='__main__': asyncio.run(main(sys.argv[1]))
