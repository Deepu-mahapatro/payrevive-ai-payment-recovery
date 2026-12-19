"""Read-only diagnostic trial using the existing fitted model and isolated payment fixtures."""
import os
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
import json

with tempfile.TemporaryDirectory() as tmp:
    os.environ.update(PAYREVIVE_STATE=tmp, PAYREVIVE_KEY_DIR=tmp, DATABASE_URL="", PAYREVIVE_AUTH="local")
    from app.workspace.gateway import initialize_gateway, project
    from app.workspace.evidence import enrich, categories
    from app.workspace.ledger import normalize
    from app.workspace.store import initialize
    initialize()
    initialize_gateway()
    binding = "d"*64
    when = datetime(2026, 12, 13, 9, 45, tzinfo=timezone.utc)
    t = when.isoformat()
    prior = dict(id="pay_prior",created_at=(when-timedelta(minutes=12)).isoformat(),
                 known_at=(when-timedelta(minutes=10)).isoformat(),method="netbanking",
                 bank="A",customer_ref="C",status="captured")
    seen = dict(prior, _bank="A",_customer="C",_seen=when.timestamp()-600)
    payment=dict(id="pay_trial",method="netbanking",status="failed",captured=False,
                 created_at=int(when.timestamp()),amount=50000,currency="INR",
                 error_source="customer",error_reason="payment_cancelled",error_step="payment_authentication")
    def trial(name, expected, history=(), bank=False, expect_score=False):
        event = dict(payment)
        if bank:
            event.update(error_source="bank",error_step="payment_authorization",error_reason="payment_failed")
        row = project(event,dict(status="attempted",amount_due=50000))
        row.update(_bank="A",_customer="C")
        enrich(binding,[row,*history],sandbox=True)
        n = sum(v is not None for v in row["features"].values())
        print(name,n,row["diagnosis_status"],row.get("predicted_cause"),row.get("confidence"),
              row["selected_action"],row.get("block_reasons"),flush=True)
        assert n==expected and bool(row.get("predicted_cause"))==expect_score
        assert not row["execution_performed"] and row["verified_paise"]==0
        return row
    trial("New customer",7)
    trial("Only method",8,[dict(seen,_bank=None,_customer=None)])
    trial("Matched bank and method",10,[dict(seen,_customer=None)])
    trial("All prior history",12,[seen])
    trial("Late observation",7,[dict(seen,_seen=when.timestamp()+2)])
    trial("Bank cold start",7,bank=True)
    path=Path(tmp)/"evidence"/binding/"history.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(dict(
        source="isolated fixture, not production definitions",
        contract=dict(version="calendar-v1",confirmed=True,timezone="Asia/Kolkata",
                      week_start="Monday",upper_paise=[10000,50000,100000,500000]),
        complete_since=(when-timedelta(days=31)).isoformat(),complete_through=t,attempts=[prior],
        payments={"pay_trial":dict(payment_time=t,amount_paise=50000,bank="A",customer_ref="C",
                                    maintenance=False,maintenance_known_at=t)})))
    scored=trial("Test export",14,expect_score=True)
    assert scored["read_only_review"] and scored["explanation"]["top_features"]
    assert trial("Complete bank evidence",14,bank=True)["diagnosis_status"]=="BLOCKED"
    print("Encoder sources:",sorted(categories()["error_source"]))
    event=dict(payment_id="pay_trial",outcome_id="fixture",outcome_source="DATABASE",outcome_status="SUCCESS",
               outcome_verified=True,attribution_verified=True,execution_authorized=True,execution_performed=True,
               simulation_only=False,recovered_amount_paise=50000)
    for name, flags, expected in [("Unattributed",dict(attribution_verified=False),0),
                                   ("Simulated",dict(simulation_only=True),0),
                                   ("Verified fixture",{},50000)]:
        r=dict(event,**flags)
        total=sum(row["verified_paise"] for row in normalize([r,r]))
        print(name, total, "paise")
        assert total==expected
