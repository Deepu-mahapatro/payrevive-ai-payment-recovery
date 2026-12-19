"""Check automatic Test schema and current owner cases without changing data."""
import asyncio
from dotenv import load_dotenv
load_dotenv('.env')
from sqlalchemy import text
from app.db.session import AsyncSessionLocal,close_database_connection
from app.recovery.automatic.checkout_flow import scope,owned_orders,require_test_mode,require_automatic_test_mode
from app.recovery.automatic.policy import eligible_actions,RecoveryContext

async def main():
    require_test_mode()
    require_automatic_test_mode()
    sc=scope()
    if not sc: raise SystemExit('Confirm the linked Test owner and Test credentials.')
    from app.recovery.automatic.case_status import explain
    for cause,c,expected in [('PERMANENT_DECLINE',.7323,'MANUAL_REVIEW'),('PERMANENT_DECLINE',.80945,'STOP_RETRY'),('AUTH_TIMEOUT',.91,'REQUEST_REAUTHENTICATION')]:
        actions=eligible_actions(RecoveryContext('TEST','failed','attempted','INR',10000,cause,c,True,True))
        if expected not in actions: raise SystemExit('Unexpected local policy')

    try:
        async with AsyncSessionLocal() as db:
            await db.execute(text('SET TRANSACTION READ ONLY'))
            for query in [
              'SELECT id,workspace_id,environment,context_key,status,attempt_count,original_payment_id,razorpay_order_id,selected_action,updated_at,recovered_amount_paise,repayment_payment_id,outcome_verified,attribution_verified,reward,posterior_updated FROM automatic_test_recoveries LIMIT 0',
              'SELECT context_key, workspace_id, environment,action,alpha,beta,update_count,updated_at FROM automatic_test_posteriors LIMIT 0',
              'SELECT workspace_id,original_payment_id,recovered_amount_paise,repayment_payment_id,attribution_verified,outcome_verified FROM unified_test_recovery_summary LIMIT 0']:
                await db.execute(text(query))
            print('PASS Test columns and linked owner')
            result=await db.execute(text("""
                SELECT a.original_payment_id,a.status,a.predicted_cause,a.confidence,a.selected_action,a.reward,a.posterior_updated,
                    a.recovered_amount_paise, v.status AS manual_status,
                    CASE WHEN v.status='VERIFIED' AND v.attribution_verified AND v.outcome_verified
                         THEN v.recovered_amount_paise ELSE 0 END AS verified_manual_paise
                FROM automatic_test_recoveries a
                LEFT JOIN verified_test_recoveries v ON v.razorpay_order_id=a.razorpay_order_id
                  AND v.authorized_by=a.workspace_id AND v.environment=a.environment
                  AND v.original_payment_id=a.original_payment_id
                WHERE a.workspace_id=:uid AND a.environment='TEST'
                AND a.razorpay_order_id=ANY(CAST(:owned AS text[]))
                ORDER BY a.updated_at DESC LIMIT 20
            """),dict(uid=sc[0],owned=list(owned_orders(sc))))
            for r in result.mappings():
                print(r["original_payment_id"],r["predicted_cause"],format(r["confidence"],".2%"))
                print("  Automatic",r["status"],r["selected_action"],explain(r))
                print("  Automatic amount INR",format(r["recovered_amount_paise"]/100,".2f"),
                      "reward",r["reward"],"posterior updated",r["posterior_updated"])
                print("  Manual",r["manual_status"] or "NONE","verified INR",format(r["verified_manual_paise"]/100,".2f"))
    finally: await close_database_connection()

if __name__=='__main__': asyncio.run(main())
