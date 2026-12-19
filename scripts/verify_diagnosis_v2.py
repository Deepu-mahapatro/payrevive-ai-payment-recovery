"""Verify Model V2 diagnosis and cold-start protection."""

import json

from app.ml.diagnosis_v2 import diagnose_v2


def main():

    print("=" * 70)
    print("PAYREVIVE - MODEL V2 DIAGNOSIS VERIFICATION")
    print("=" * 70)

    features = {
        "error_source": "bank",
        "error_step": "payment_authorization",
        "error_reason": "payment_failed",
        "payment_method": "netbanking",

        "amount_rupees": 500.0,
        "hour_of_day": 20,
        "day_of_week": 6,
        "is_month_end": 0,

        "bank_success_rate_1h": None,
        "bank_failure_count_1h": None,
        "method_success_rate_1h": None,
        "customer_success_rate_30d": None,
        "customer_failure_count_7d": None,

        "bank_history_count_1h": 0,
        "method_history_count_1h": 0,
        "customer_history_count_30d": 0,
        "customer_history_count_7d": 0,

        "bank_history_available": 0,
        "method_history_available": 0,
        "customer_history_available_30d": 0,
        "customer_history_available_7d": 0,
    }

    result = diagnose_v2(
        payment_id="pay_verify_v2",
        features=features,
        include_shap=True,
    )

    print(json.dumps(result, indent=4))

    assert result["predicted_cause"] is not None, result

    assert result["confidence"] is not None

    assert result["diagnosis_status"] == (
        "REQUIRES_VERIFICATION"
    )

    assert result["recovery_blocked"] is True

    assert result[
        "automatic_payment_retry_allowed"
    ] is False

    assert result["manual_review_required"] is True

    print("\n[PASSED] Cold-start diagnosis")
    print("[PASSED] Missing history handling")
    print("[PASSED] Bank category compatibility")
    print("[PASSED] Automatic retry protection")

    explanation = result.get("explanation")

    assert explanation is not None

    assert explanation["status"] == (
        "AVAILABLE"
    ), explanation

    print("[PASSED] SHAP explanation")

    invalid = features.copy()

    invalid["error_source"] = (
        "unsupported_gateway_category"
    )

    blocked = diagnose_v2(
        payment_id="pay_verify_invalid",
        features=invalid,
        include_shap=False,
    )

    assert blocked["diagnosis_status"] == "BLOCKED"

    assert blocked["predicted_cause"] is None

    print("[PASSED] Unsupported category protection")

    missing = features.copy()

    del missing["amount_rupees"]

    blocked = diagnose_v2(
        payment_id="pay_verify_missing",
        features=missing,
        include_shap=False,
    )

    assert blocked["diagnosis_status"] == "BLOCKED"

    print("[PASSED] Missing mandatory feature protection")

    inconsistent = features.copy()

    inconsistent["bank_history_available"] = 1

    blocked = diagnose_v2(
        payment_id="pay_verify_history",
        features=inconsistent,
        include_shap=False,
    )

    assert blocked["diagnosis_status"] == "BLOCKED"

    print("[PASSED] Historical consistency protection")

    print("\n" + "=" * 70)
    print("MODEL V2 VERIFICATION: PASSED")
    print("=" * 70)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
