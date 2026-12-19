"""Validate sampled model inputs, evidence matching and simulation using an archived diagnosis."""
import json
import os
import tempfile
from datetime import datetime, timezone
import numpy as np
from app.workspace.lab import sample, simulate
from app.workspace.store import ROOT
from app.workspace.evidence import supplement
from app.features.feature_schema import build_feature_schema
from app.recovery.posterior_state import create_policy_state
from app.recovery.recovery_policy import make_recovery_decision
from scripts.verify_simulation_pipeline import load_original_configuration

for _, features in sample(500,42):
    build_feature_schema(features)
print("500 complete inputs validated")
with tempfile.TemporaryDirectory() as tmp:
    os.environ['PAYREVIVE_STATE']=tmp
    path=ROOT / tmp / "evidence" / "pay_A.json"
    path.parent.mkdir()
    now=datetime.now(timezone.utc)
    item=dict(payment_id='pay_A',amount_paise=50000,payment_time=now.isoformat(),
              as_of=now.isoformat(),source='isolated validation',features=features)
    path.write_text(json.dumps(item))
    assert supplement('pay_A',50000,now,{'error_reason':features['error_reason']})==features
    for bad in [dict(amount_paise=50100),dict(as_of='2099-01-01T00:00:00Z')]:
        path.write_text(json.dumps(dict(item,**bad)))
        try:
            supplement('pay_A',50000,now,{})
        except ValueError:
            continue
        raise AssertionError('Invalid evidence accepted')
print("Matching evidence accepted. Incorrect amount and future data rejected.")
saved=json.loads((ROOT/'artifacts/metadata/recovery_example_decision.json').read_text())['payload']
diagnosis=saved['diagnosis']
state=create_policy_state()
features=dict(payment_method='card',bank_success_rate_1h=0.8067,customer_success_rate_30d=0.995)
operation=dict(payment_status='FAILED',amount=1000.0,attempt_number=1,previous_attempt_resolved=True,
               retry_authorized=True,gateway_retry_allowed=True,customer_contact_allowed=True,bank_available=True)
context=dict(features,predicted_cause=diagnosis['predicted_cause'],amount=1000.0,attempt_number=1)
result=make_recovery_decision(diagnosis,context,operation,state,np.random.default_rng(42),decision_id='check')
outcome,learned=simulate(result,features,1000.,42,state,load_original_configuration()[0].get_outcome_arguments())
assert learned and outcome['outcome_source']=='SYNTHETIC_SIMULATION' and 'check' in state['processed_feedback']
print('Archived diagnosis → decision → simulation → isolated feedback passed')
