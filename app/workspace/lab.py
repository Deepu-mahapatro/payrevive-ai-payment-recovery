"""Run the original model and a private, disposable recovery policy per batch."""
import csv
import json
import logging
import random
from datetime import datetime, timezone
from .store import ROOT, database


def now():
    return datetime.now(timezone.utc).isoformat()


def sample(size, seed):
    from app.ml.feature_engineering import RAW_FEATURES, BOOLEAN_FEATURES, INTEGER_FEATURES, RATE_FEATURES
    with (ROOT/"data/test/payrevive_test.csv").open() as f:
        records = list(csv.DictReader(f))
    for index in random.Random(seed).sample(range(len(records)),size):
        features = {}
        for name in RAW_FEATURES:
            value = records[index][name]
            if name in BOOLEAN_FEATURES:
                value = {"True": True, "False": False}[value]
            elif name in INTEGER_FEATURES:
                value = int(value)
            elif name in RATE_FEATURES:
                value = float(value)
            features[name] = value
        yield index, features


def simulate(result, features, amount, seed, state, arguments, episode=None):
    from app.simulation.outcome_simulator import simulate_recovery_outcome, SIMULATION_ACTIONS
    from app.recovery.feedback import update_feedback
    diagnosis = result.get("diagnosis") or {}
    action = result.get("selected_action")
    if not diagnosis.get("predicted_cause") or action not in SIMULATION_ACTIONS or action == "STOP_RETRY":
        return {},False
    outcome = simulate_recovery_outcome(
        context=dict(predicted_cause=diagnosis["predicted_cause"],amount=amount,
                     bank_success_rate_1h=features["bank_success_rate_1h"],
                     customer_success_rate_30d=features["customer_success_rate_30d"],attempt_number=1),
        action=action,seed=seed,episode_id=episode or result["decision_id"],**arguments)
    learning = result["learning_allowed"] and result["feedback_expected"]
    if learning:
        feedback = {key:outcome[key] for key in (
            "recovery_success","recovered_amount","recovery_cost","recovery_time_minutes")}
        update_feedback(state,dict(feedback,decision_id=result["decision_id"]))
    return outcome,learning


def run(identifier,size,rupees,seed):
    try:
        import numpy as np
        from app.ml.runtime import initialize_ml_runtime
        from app.recovery.recovery_pipeline import diagnose_and_recommend_recovery
        from app.recovery.posterior_state import create_policy_state
        from scripts.verify_simulation_pipeline import load_original_configuration
        initialize_ml_runtime()
        manager,_ = load_original_configuration()
        arguments = manager.get_outcome_arguments()
        state = create_policy_state()
        rng = np.random.default_rng(seed)
        operation = dict(payment_status="FAILED",amount=float(rupees),attempt_number=1,
                         previous_attempt_resolved=True,retry_authorized=True,
                         gateway_retry_allowed=True,customer_contact_allowed=True,bank_available=True)
        rows = []
        for i,(index,features) in enumerate(sample(size,seed),1):
            key = identifier + "-" + str(i)
            started = now()
            result = diagnose_and_recommend_recovery(features,operation,state,rng,decision_id=key)
            diagnosis = result.get("diagnosis") or {}
            if not diagnosis:
                raise RuntimeError("No diagnosis payload returned")
            decided = now()
            outcome,learned = simulate(result,features,float(rupees),seed,state,arguments,episode=f"sample-{index}-{i}")
            ended = now()
            rows.append(dict(
                payment_id="sim_"+key,created_at=started,amount=rupees*100,currency="INR",
                status="failed",method=features["payment_method"],error_reason=features["error_reason"],
                error_source=features["error_source"],error_step=features["error_step"],
                dataset_index=index,seed=seed,policy_context=result.get("context"),eligibility={"eligible":result.get("eligible_actions"),"excluded":result.get("excluded_actions")},features=features,diagnosis_status=diagnosis["diagnosis_status"],
                predicted_cause=diagnosis.get("predicted_cause"),confidence=diagnosis.get("confidence"),
                explanation=diagnosis.get("explanation"),model_version=diagnosis.get("model_version"),
                diagnosis_ms=diagnosis.get("latency_ms"),predicted_at=decided,
                block_reasons=[diagnosis["fallback_reason"]] if diagnosis.get("fallback_reason") else [],
                decision_id=key,decision_status=result["decision_status"],selected_action=result["selected_action"],
                decision_evidence={"reason":result.get("reason")},selection_method=result["selection_method"],action_scores=result.get("action_scores"),
                decision_ms=result.get("end_to_end_latency_ms"),decided_at=decided,
                execution_status="SIMULATED" if outcome else "SKIPPED",execution_performed=False,
                execution_authorized=False,executed_at=ended,simulation_only=True,
                outcome_status=("SIMULATED_SUCCESS" if outcome["recovery_success"] else "SIMULATED_FAILURE")
                    if outcome else "SKIPPED",simulated_paise=round(outcome.get("recovered_amount",0)*100),
                verified_paise=0,observed_at=ended,learning_mode="BATCH_ONLY",posterior_updated=learned,
                feedback_status="SIMULATED" if learned else "NOT_ELIGIBLE",
                reward=outcome.get("reward") if learned else None,calculated_at=ended))
            with database() as db:
                db.execute("UPDATE runs SET completed=? WHERE id=?",(i,identifier))
        payload = json.dumps(rows,allow_nan=False,default=lambda obj:obj.item())
        with database() as db:
            db.execute("UPDATE runs SET state='complete',payload=? WHERE id=?",(payload,identifier))
    except Exception as exc:
        logging.exception("Lab run failed")
        message = type(exc).__name__ + " — check the WSL server log and ML dependencies."
        if "Python 3.13" in str(exc):
            message="Activate your WSL Python 3.13 environment and restart."
        if isinstance(exc,ModuleNotFoundError):
            message = "Missing Python package: "+str(exc.name)+". Use your trained WSL environment."
        with database() as db:
            db.execute("UPDATE runs SET state='failed',error=? WHERE id=?",(message,identifier))
