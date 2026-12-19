"""One row per payment. Join each outcome to its own decision and execution."""
import json
from datetime import datetime
from decimal import Decimal

from .store import database, simulation_rows

from app.services.explanation_adapter_v2 import (
    normalize_explanation,
)


# No raw webhook, customer or credential fields are returned.
QUERY = """
SELECT p.razorpay_payment_id AS payment_id, p.amount, p.currency, p.method, p.status,
 p.captured, p.error_code, p.error_source, p.error_reason, p.error_step, p.error_description,
 p.razorpay_created_at AS created_at, o.razorpay_order_id AS order_id,
 o.amount_due, o.status AS order_status, o.attempts,
 pr.id AS prediction_id, pr.diagnosis_status, pr.predicted_cause, pr.confidence,
 pr.explanation, pr.compatibility, pr.block_reasons, pr.model_version,
 pr.class_probabilities, pr.confidence_level, pr.calibration_version,
 pr.latency_ms AS diagnosis_ms, pr.created_at AS predicted_at,
 d.id AS decision_id, d.selected_action, d.decision_status, d.selection_method,
 d.explanation AS decision_evidence, e.eligibility, f.reasons AS feedback_reasons, pr.input_features AS features, d.action_scores, d.latency_ms AS decision_ms, d.created_at AS decided_at,
 e.id AS execution_id, e.execution_status, e.execution_performed, e.execution_authorized,
 e.block_reasons AS execution_reasons, e.created_at AS executed_at,
 r.id AS outcome_id, r.outcome_source, f.alpha_increment, f.beta_increment, r.outcome_status, r.outcome_verified, r.attribution_verified,
 r.simulation_only, r.recovered_amount_paise, r.observed_at, r.learning_mode,
 r.posterior_updated, r.feedback_status, f.reward, f.calculated_at
FROM payments p LEFT JOIN orders o ON p.order_id=o.id
LEFT JOIN predictions pr ON pr.payment_id=p.id
LEFT JOIN recovery_decisions d ON d.payment_id=p.id AND d.prediction_id=pr.id
LEFT JOIN recovery_executions e ON e.decision_id=d.id AND e.payment_id=p.id
LEFT JOIN recovery_outcomes r ON r.execution_id=e.id AND r.payment_id=p.id
LEFT JOIN recovery_feedback f ON f.outcome_id=r.id
WHERE p.currency='INR'
ORDER BY p.razorpay_created_at DESC, p.razorpay_payment_id, d.created_at DESC, e.created_at DESC
"""


def normalize(records):
    payments = {}
    for record in records:
        row = dict(record)

        if str(row.get("model_version") or "").startswith("2."):

            features = row.get("features") or {}
            explanation = row.get("explanation")

            if isinstance(features, str):
                features = json.loads(features)

            if isinstance(explanation, str):
                explanation = json.loads(explanation)

            row["features"] = features

            row["explanation"] = normalize_explanation(
                explanation,
                features=features,
                predicted_cause=row.get("predicted_cause"),
                confidence=row.get("confidence"),
            )

            compatibility = row.get("compatibility") or {}

            if isinstance(compatibility, str):
                compatibility = json.loads(compatibility)

            compatibility = dict(compatibility)

            missing = [
                key for key, value in features.items()
                if value is None
            ]

            compatibility.update({
                "feature_version": "2.0.0",
                "feature_count": len(features),
                "available_feature_count": (
                    len(features) - len(missing)
                ),
                "missing_feature_count": len(missing),
                "missing_features": missing,
            })

            row["compatibility"] = compatibility

        if row["payment_id"] in payments:
            continue
        for name, value in row.items():
            if isinstance(value, datetime):
                row[name] = value.isoformat()
            elif isinstance(value, Decimal):
                row[name] = float(value)
            elif name in {"decision_evidence", "feedback_reasons","features","eligibility","compatibility", "explanation", "action_scores", "execution_reasons",
                          "block_reasons", "class_probabilities"} and isinstance(value, str):
                row[name] = json.loads(value)
        row["verified_paise"] = 0
        if row.get("outcome_id") and row.get("outcome_source")=="DATABASE":
            from app.services.analytics_calculation_service import analytics_calculation_service
            keys="outcome_source outcome_status outcome_verified attribution_verified execution_authorized execution_performed simulation_only recovered_amount_paise".split()
            try:
                row["verified_paise"]=analytics_calculation_service.verified_recovered_amount(
                    **{k:row.get(k) for k in keys})
            except ValueError:
                row["verification_issue"]="Invalid or incomplete verification evidence"
        payments[row["payment_id"]] = row
    return list(payments.values())


async def ledger(uid, source):
    if source == "synthetic":
        return simulation_rows(uid)
    if source not in ("stored","test"):
        raise ValueError("Unknown ledger")
    from sqlalchemy import text
    from app.db.session import AsyncSessionLocal
    async with AsyncSessionLocal() as session:
        rows = normalize((await session.execute(text(QUERY))).mappings())
        tasks=(await session.execute(text("""
            SELECT payload->>'payment_id' AS payment_id, status, created_at FROM task_outbox
            UNION ALL SELECT payment_id,status,updated_at FROM task_executions
            ORDER BY 3 DESC
        """))).mappings()
        latest={}
        for row in tasks:
            latest.setdefault(row["payment_id"],row["status"])
        for row in rows:
            row["archived"]=True
            if not row.get("prediction_id"):
                row["processing"]=latest.get(row["payment_id"])
    with database() as db:
        test_orders = {item[0] for item in db.execute("SELECT order_id FROM checkout WHERE uid=?",(uid,))}
    return [r for r in rows if (r["order_id"] in test_orders) == (source == "test")]


def reconcile_settled_orders(rows):
    """Project a settled order across attempts in one merchant and source.

    Preserve the original execution and outcome. A capture alone is not proof
    that the whole order was paid or that a recovery caused it.
    """
    paid = {r["order_id"] for r in rows
            if r.get("order_id") and r.get("order_status") == "paid"}
    for row in rows:
        if row.get("order_id") in paid:
            row.update(order_status="paid", amount_due=0)
        if row.get("status") != "failed":
            continue
        if row.get("order_status") != "paid" and row.get("amount_due") != 0:
            continue
        row["settled"] = True
        if row.get("selected_action") != "STOP_RETRY":
            row["prior_action"] = row.get("selected_action")
            row["prior_decision_evidence"] = row.get("decision_evidence")
            row.update(selected_action="STOP_RETRY", decision_status="ORDER_SETTLED",
                       decision_evidence={"reason": "Order settled. No further payment is due."})
    return rows


# Verified Test Mode recovery enrichment.
_original_workspace_ledger = ledger


async def ledger(uid, source):

    records = await _original_workspace_ledger(uid, source)

    if source != "test":
        return records

    from app.recovery.automatic.dashboard import (
        enrich_test_records,
    )

    if not isinstance(records, list):
        raise TypeError("Unexpected workspace ledger result")

    return await enrich_test_records(records, uid)
