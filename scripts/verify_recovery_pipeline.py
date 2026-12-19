
"""Verify recovery policy, safety and feedback learning."""

import json
import math
import sys
from copy import deepcopy
from pathlib import Path

import cloudpickle
import numpy as np

from scripts.verify_diagnosis_pipeline import (
    normalize,
    compare_payloads,
)


ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "artifacts" / "models"
METADATA_DIR = ROOT / "artifacts" / "metadata"

PIPELINE_PATH = MODEL_DIR / "recovery_policy_pipeline.pkl"
INITIAL_STATE_PATH = MODEL_DIR / "recovery_initial_state.pkl"
WARMUP_PATH = MODEL_DIR / "recovery_warmup_states.pkl"
SIMULATION_PATH = MODEL_DIR / "recovery_simulation_states.pkl"

FIXTURES_PATH = (
    METADATA_DIR / "recovery_reload_test_inputs.json"
)

EXPECTED_ACTIONS = {
    "IMMEDIATE_RETRY",
    "DELAYED_RETRY",
    "REQUEST_REAUTHENTICATION",
    "REQUEST_CORRECTION",
    "NOTIFY_CUSTOMER",
    "ESCALATE_MERCHANT",
    "MANUAL_REVIEW",
    "STOP_RETRY",
}

LEARNABLE_ACTIONS = EXPECTED_ACTIONS - {
    "MANUAL_REVIEW",
    "STOP_RETRY",
}

RETRY_ACTIONS = {
    "IMMEDIATE_RETRY",
    "DELAYED_RETRY",
}

EXPECTED_CLASSES = {
    "AUTH_TIMEOUT",
    "BANK_DOWNTIME",
    "INSUFFICIENT_FUNDS",
    "MERCHANT_ERROR",
    "NETWORK_TRANSIENT",
    "PERMANENT_DECLINE",
    "WRONG_CREDENTIALS",
}


def load_pickle(path):
    """Load trusted recovery artifact."""

    with path.open("rb") as file:
        return cloudpickle.load(file)


def load_json(path):
    """Load saved test fixtures."""

    with path.open("r", encoding="utf-8") as file:
        return json.load(file)


def verify_recovery_pipeline():
    """Execute recovery verification checks."""

    results = []

    def check(name, condition, detail=""):
        passed = bool(condition)
        results.append((name, passed))

        status = "PASSED" if passed else "FAILED"
        print(f"[{status}] {name}")

        if not passed and detail:
            print(f"         {detail}")

        return passed

    def heading(name):
        print(f"\n{name}")
        print("-" * 65)

    def compare(name, actual, expected):
        matched, reason = compare_payloads(
            normalize(actual),
            normalize(expected),
        )

        return check(name, matched, reason)

    heading("RECOVERY PIPELINE VERIFICATION")

    heading("DEPENDENCY VERIFICATION")

    paths = [
        PIPELINE_PATH,
        INITIAL_STATE_PATH,
        WARMUP_PATH,
        SIMULATION_PATH,
        FIXTURES_PATH,
    ]

    for path in paths:
        check(f"{path.name} exists", path.is_file())

    if not all(passed for _, passed in results):
        raise RuntimeError("Required dependencies are missing")

    pipeline = load_pickle(PIPELINE_PATH)
    initial_state = load_pickle(INITIAL_STATE_PATH)
    warmup_states = load_pickle(WARMUP_PATH)
    simulation_states = load_pickle(SIMULATION_PATH)
    fixtures = load_json(FIXTURES_PATH)

    heading("PIPELINE CONFIGURATION")

    check("Recovery pipeline loaded", isinstance(pipeline, dict))

    check(
        "Artifact version",
        pipeline["artifact_version"] == "1.0.0",
    )

    check(
        "Model version",
        pipeline["model_version"] == "1.0.0",
    )

    check(
        "Policy version",
        pipeline["policy_version"] == "1.0.0",
    )

    check(
        "Recovery algorithm",
        pipeline["algorithm"]
        == "CONTEXT_AWARE_ENHANCED_THOMPSON_SAMPLING",
    )

    check(
        "Failure class mapping",
        set(pipeline["class_names"]) == EXPECTED_CLASSES,
    )

    check(
        "Recovery action mapping",
        set(pipeline["recovery_actions"]) == EXPECTED_ACTIONS,
    )

    check(
        "Learnable action mapping",
        set(pipeline["learnable_actions"]) == LEARNABLE_ACTIONS,
    )

    check(
        "Simulation only",
        pipeline["simulation_only"] is True,
    )

    check(
        "Automatic payment retry disabled",
        pipeline["automatic_payment_retry_allowed"] is False,
    )

    check(
        "Execution authorization disabled",
        pipeline["execution_authorized"] is False,
    )

    check(
        "Deployment not approved",
        pipeline["deployment_status"] == "NOT_APPROVED",
    )

    heading("RECOVERY FUNCTION VERIFICATION")

    required_functions = [
        "create_policy_state",
        "evaluate_safety",
        "build_context",
        "get_action_posterior",
        "calculate_posterior_statistics",
        "select_action",
        "register_decision",
        "validate_feedback",
        "update_feedback",
        "make_recovery_decision",
        "diagnose_and_recommend_recovery",
    ]

    for name in required_functions:
        check(
            f"{name} callable",
            callable(pipeline.get(name)),
        )

    create_state = pipeline["create_policy_state"]
    make_decision = pipeline["make_recovery_decision"]
    update_feedback = pipeline["update_feedback"]
    get_posterior = pipeline["get_action_posterior"]
    diagnose_and_recover = pipeline[
        "diagnose_and_recommend_recovery"
    ]

    heading("INITIAL POLICY STATE VERIFICATION")

    fresh_state = create_state()

    compare(
        "Fresh state matches saved initial state",
        fresh_state,
        initial_state,
    )

    compare(
        "Embedded initial state matches saved state",
        pipeline["initial_policy_state"],
        initial_state,
    )

    for key in [
        "posteriors",
        "pending_decisions",
        "processed_feedback",
    ]:
        check(
            f"Initial {key} empty",
            initial_state[key] == {},
        )

    for key in [
        "total_decisions",
        "total_feedback",
        "total_learning_updates",
        "total_successes",
        "total_failures",
        "total_recovery_cost",
        "total_recovered_amount",
        "total_recovery_time_minutes",
    ]:
        check(
            f"Initial {key} zero",
            initial_state[key] == 0,
        )

    heading("SIMULATION STATE VERIFICATION")

    check(
        "Warmup states loaded",
        isinstance(warmup_states, dict),
    )

    check(
        "Warmup states simulation only",
        warmup_states["simulation_only"] is True,
    )

    check(
        "Warmup states available",
        len(warmup_states["states"]) > 0,
    )

    check(
        "Simulation states loaded",
        isinstance(simulation_states, dict),
    )

    check(
        "Simulation states simulation only",
        simulation_states["simulation_only"] is True,
    )

    check(
        "Simulation deployment disabled",
        simulation_states["deployment_allowed"] is False,
    )

    check(
        "Simulation states available",
        len(simulation_states["states"]) > 0,
    )

    print("Warmup states:", len(warmup_states["states"]))
    print("Simulation states:", len(simulation_states["states"]))

    heading("TEST FIXTURE VERIFICATION")

    policy_cases = fixtures["policy_cases"]
    integration_case = fixtures["integration_case"]

    check(
        "Fixtures simulation only",
        fixtures["simulation_only"] is True,
    )

    check(
        "Policy fixture count",
        len(policy_cases) == 5,
    )

    check(
        "Integration fixture available",
        isinstance(integration_case, dict),
    )

    def verify_decision(decision, state):
        """Validate common decision requirements."""

        action = decision["selected_action"]

        check(
            "Selected action valid",
            action in EXPECTED_ACTIONS,
        )

        check(
            "Simulation restriction preserved",
            decision["simulation_only"] is True,
        )

        check(
            "Automatic retry remains disabled",
            decision["automatic_payment_retry_allowed"] is False,
        )

        check(
            "Execution remains unauthorized",
            decision["execution_authorized"] is False,
        )

        latency = float(decision["latency_ms"])

        check(
            "Valid decision latency",
            math.isfinite(latency) and latency >= 0,
        )

        if decision["learning_allowed"]:
            check(
                "Selected action learnable",
                action in LEARNABLE_ACTIONS,
            )

            check(
                "Selected action eligible",
                action in decision["eligible_actions"],
            )

            check(
                "Feedback expected",
                decision["feedback_expected"] is True,
            )

            check(
                "Decision registered",
                decision["decision_id"]
                in state["pending_decisions"],
            )

            scores = decision["action_scores"]

            check(
                "Action scores available",
                len(scores) > 0,
            )

            check(
                "Action score coverage",
                {item["action"] for item in scores}
                == set(decision["eligible_actions"]),
            )

            check(
                "Sampled probabilities valid",
                all(
                    0 <= item["sampled_probability"] <= 1
                    for item in scores
                ),
            )

            check(
                "Positive posterior parameters",
                all(
                    item["alpha"] > 0 and item["beta"] > 0
                    for item in scores
                ),
            )

            check(
                "Highest sampled action selected",
                bool(scores)
                and scores[0]["action"] == action
                and math.isclose(
                    scores[0]["sampled_probability"],
                    max(
                        item["sampled_probability"]
                        for item in scores
                    ),
                ),
            )

            check(
                "Context available",
                isinstance(decision["context"], dict)
                and len(decision["context"]) == 6,
            )

            check(
                "Context key available",
                bool(decision["context_key"]),
            )

        else:
            check(
                "Non-learning feedback disabled",
                decision["feedback_expected"] is False,
            )

            check(
                "Non-learning decision not pending",
                decision["decision_id"]
                not in state["pending_decisions"],
            )

        print("Selected action:", action)
        print("Decision status:", decision["decision_status"])

    heading("RECOVERY DECISION REPRODUCIBILITY")

    for case in policy_cases:
        print(f"\nTest case: {case['name']}")

        try:
            state = create_state()

            decision = make_decision(
                deepcopy(case["diagnosis"]),
                deepcopy(case["payment_context"]),
                deepcopy(case["operational_context"]),
                state,
                np.random.default_rng(case["seed"]),
                decision_id=case["decision_id"],
            )

            compare(
                "Saved decision reproducibility",
                decision,
                case["expected_payload"],
            )

            verify_decision(decision, state)

        except Exception as error:
            check(
                "Recovery decision execution",
                False,
                f"{type(error).__name__}: {error}",
            )

    heading("SAFETY POLICY VERIFICATION")

    base_case = next(
        case for case in policy_cases
        if case["name"] == "HIGH_CONFIDENCE_NETWORK_FAILURE"
    )

    safety_cases = [
        (
            "Low confidence",
            {
                "confidence": 0.30,
                "confidence_level": "LOW",
                "diagnosis_status": "UNCERTAIN",
                "recovery_policy_allowed": False,
                "manual_review_required": True,
            },
            {},
            "MANUAL_REVIEW",
            RETRY_ACTIONS,
        ),
        (
            "Unverified confidence",
            {"confidence_verified": False},
            {},
            "MANUAL_REVIEW",
            RETRY_ACTIONS,
        ),
        (
            "Unauthorized retry",
            {},
            {"retry_authorized": False},
            None,
            RETRY_ACTIONS,
        ),
        (
            "Gateway retry prohibited",
            {},
            {"gateway_retry_allowed": False},
            None,
            RETRY_ACTIONS,
        ),
        (
            "Maximum attempts reached",
            {},
            {"attempt_number": 3},
            None,
            RETRY_ACTIONS,
        ),
        (
            "Previous attempt unresolved",
            {},
            {"previous_attempt_resolved": False},
            "MANUAL_REVIEW",
            RETRY_ACTIONS,
        ),
        (
            "Bank unavailable",
            {},
            {"bank_available": False},
            None,
            {"IMMEDIATE_RETRY"},
        ),
        (
            "Customer contact prohibited",
            {},
            {"customer_contact_allowed": False},
            None,
            {
                "NOTIFY_CUSTOMER",
                "REQUEST_CORRECTION",
                "REQUEST_REAUTHENTICATION",
            },
        ),
        (
            "Already recovered payment",
            {},
            {"payment_status": "RECOVERED"},
            "STOP_RETRY",
            RETRY_ACTIONS,
        ),
        (
            "Permanent decline",
            {"predicted_cause": "PERMANENT_DECLINE"},
            {},
            "STOP_RETRY",
            RETRY_ACTIONS,
        ),
    ]

    for index, case in enumerate(safety_cases):
        (
            name,
            diagnosis_changes,
            operational_changes,
            expected_action,
            prohibited_actions,
        ) = case

        print(f"\nSafety test: {name}")

        try:
            diagnosis = deepcopy(base_case["diagnosis"])
            payment = deepcopy(base_case["payment_context"])
            operational = deepcopy(
                base_case["operational_context"]
            )

            diagnosis.update(diagnosis_changes)
            operational.update(operational_changes)

            payment["predicted_cause"] = diagnosis[
                "predicted_cause"
            ]

            payment["diagnosis_confidence"] = diagnosis[
                "confidence"
            ]

            payment["attempt_number"] = operational[
                "attempt_number"
            ]

            state = create_state()

            decision = make_decision(
                diagnosis,
                payment,
                operational,
                state,
                np.random.default_rng(42),
                decision_id=f"SAFETY-TEST-{index}",
            )

            check(
                "Prohibited actions excluded",
                not (
                    set(decision["eligible_actions"])
                    & prohibited_actions
                ),
            )

            check(
                "Prohibited action not selected",
                decision["selected_action"]
                not in prohibited_actions,
            )

            if expected_action is not None:
                check(
                    "Expected safe action selected",
                    decision["selected_action"]
                    == expected_action,
                )

            verify_decision(decision, state)

        except Exception as error:
            check(
                "Safety test execution",
                False,
                f"{type(error).__name__}: {error}",
            )

    heading("FEEDBACK LEARNING VERIFICATION")

    def verify_feedback(recovery_success):
        """Verify successful and failed recovery learning."""

        state = create_state()

        decision = make_decision(
            deepcopy(base_case["diagnosis"]),
            deepcopy(base_case["payment_context"]),
            deepcopy(base_case["operational_context"]),
            state,
            np.random.default_rng(42),
            decision_id=f"FEEDBACK-TEST-{recovery_success}",
        )

        if not decision["learning_allowed"]:
            raise RuntimeError(
                "Feedback test requires a learnable decision"
            )

        context_key = decision["context_key"]
        action = decision["selected_action"]

        before = deepcopy(
            get_posterior(state, context_key, action)
        )

        check(
            "Initial alpha equals one",
            before["alpha"] == 1.0,
        )

        check(
            "Initial beta equals one",
            before["beta"] == 1.0,
        )

        feedback = {
            "decision_id": decision["decision_id"],
            "recovery_success": recovery_success,
            "recovered_amount": (
                float(decision["amount"])
                if recovery_success else 0.0
            ),
            "recovery_cost": 5.0,
            "recovery_time_minutes": 10.0,
        }

        response = update_feedback(
            state,
            deepcopy(feedback),
        )

        print("Feedback response:", response)

        after = get_posterior(
            state,
            context_key,
            action,
        )

        check(
            "Alpha update correct",
            after["alpha"]
            == before["alpha"] + recovery_success,
        )

        check(
            "Beta update correct",
            after["beta"]
            == before["beta"] + (1 - recovery_success),
        )

        check(
            "Posterior observation incremented",
            after["observations"]
            == before["observations"] + 1,
        )

        check(
            "Learning update recorded",
            state["total_learning_updates"] == 1,
        )

        check(
            "Feedback recorded",
            state["total_feedback"] == 1,
        )

        check(
            "Success counter correct",
            state["total_successes"] == recovery_success,
        )

        check(
            "Failure counter correct",
            state["total_failures"] == 1 - recovery_success,
        )

        check(
            "Recovery cost recorded",
            math.isclose(
                state["total_recovery_cost"],
                feedback["recovery_cost"],
            ),
        )

        check(
            "Recovered amount recorded",
            math.isclose(
                state["total_recovered_amount"],
                feedback["recovered_amount"],
            ),
        )

        check(
            "Recovery time recorded",
            math.isclose(
                state["total_recovery_time_minutes"],
                feedback["recovery_time_minutes"],
            ),
        )

        check(
            "Decision removed from pending state",
            decision["decision_id"]
            not in state["pending_decisions"],
        )

        check(
            "Decision feedback processed",
            decision["decision_id"]
            in state["processed_feedback"],
        )

        print("Posterior before:", before)
        print("Posterior after:", after)

        heading("DUPLICATE FEEDBACK VERIFICATION")

        snapshot = deepcopy(state)

        duplicate_response = update_feedback(
            state,
            deepcopy(feedback),
        )

        print("Duplicate response:", duplicate_response)

        check(
            "Duplicate feedback leaves state unchanged",
            state == snapshot,
        )

        check(
            "Duplicate learning prevented",
            state["total_learning_updates"] == 1,
        )

        heading("CONFLICTING FEEDBACK VERIFICATION")

        conflicting_feedback = deepcopy(feedback)
        conflicting_feedback["recovery_cost"] += 1.0

        rejected = False

        try:
            update_feedback(
                state,
                conflicting_feedback,
            )

        except ValueError:
            rejected = True

        check(
            "Conflicting feedback rejected",
            rejected,
        )

        check(
            "Conflicting feedback leaves state unchanged",
            state == snapshot,
        )

        heading("UNKNOWN FEEDBACK VERIFICATION")

        unknown_feedback = deepcopy(feedback)
        unknown_feedback["decision_id"] = "UNKNOWN-DECISION"

        rejected = False

        try:
            update_feedback(
                state,
                unknown_feedback,
            )

        except ValueError:
            rejected = True

        check(
            "Unknown feedback rejected",
            rejected,
        )

        check(
            "Unknown feedback leaves state unchanged",
            state == snapshot,
        )

    for outcome in [1, 0]:
        print(
            "\nFeedback outcome:",
            "SUCCESS" if outcome else "FAILURE",
        )

        try:
            verify_feedback(outcome)

        except Exception as error:
            check(
                "Feedback learning execution",
                False,
                f"{type(error).__name__}: {error}",
            )

    heading("END-TO-END INTEGRATION VERIFICATION")

    try:
        state = create_state()

        decision = diagnose_and_recover(
            deepcopy(integration_case["payment_features"]),
            deepcopy(integration_case["operational_context"]),
            state,
            np.random.default_rng(integration_case["seed"]),
            decision_id=integration_case["decision_id"],
        )

        compare(
            "End-to-end payload reproducibility",
            decision,
            integration_case["expected_payload"],
        )

        verify_decision(decision, state)

        diagnosis = decision["diagnosis"]

        check(
            "Integrated diagnosis cause",
            diagnosis["predicted_cause"] == "AUTH_TIMEOUT",
        )

        check(
            "Integrated confidence verified",
            diagnosis["confidence_verified"] is True,
        )

        check(
            "Calibrated confidence source",
            diagnosis["confidence_source"]
            == "CALIBRATED_MODEL_PIPELINE",
        )

        check(
            "Integrated explanation available",
            diagnosis["explanation_status"] == "AVAILABLE",
        )

        check(
            "Integrated recovery recommendation",
            decision["selected_action"]
            == "REQUEST_REAUTHENTICATION",
        )

        latency = float(decision["end_to_end_latency_ms"])

        check(
            "Valid end-to-end latency",
            math.isfinite(latency) and latency >= 0,
        )

        print("Predicted cause:", diagnosis["predicted_cause"])
        print("Confidence:", diagnosis["confidence"])
        print("Recovery action:", decision["selected_action"])
        print(f"End-to-end latency: {latency:.2f} ms")

    except Exception as error:
        check(
            "End-to-end integration execution",
            False,
            f"{type(error).__name__}: {error}",
        )

    heading("INITIAL STATE PRESERVATION")

    compare(
        "Saved initial state remains clean",
        initial_state,
        create_state(),
    )

    compare(
        "Embedded initial state remains clean",
        pipeline["initial_policy_state"],
        create_state(),
    )

    passed = sum(status for _, status in results)
    failed = len(results) - passed

    heading("VERIFICATION SUMMARY")

    print(f"Total Checks : {len(results)}")
    print(f"Passed       : {passed}")
    print(f"Failed       : {failed}")
    print(
        f"Status       : "
        f"{'PASSED' if failed == 0 else 'FAILED'}"
    )

    if failed:
        heading("FAILED CHECKS")

        for name, status in results:
            if not status:
                print(f"- {name}")

    return failed == 0


if __name__ == "__main__":
    try:
        success = verify_recovery_pipeline()
        sys.exit(0 if success else 1)

    except Exception as error:
        print(f"\n[FAILED] {type(error).__name__}: {error}")
        sys.exit(1)
