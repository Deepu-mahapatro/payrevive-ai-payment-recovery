"""Generate protected recovery recommendations."""

import json
import logging
import time

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.schemas.recovery_context import (
    RecoveryEligibilityResult,
)

from app.schemas.recovery_decision import (
    RecoveryDecisionExplanation,
    RecoveryDecisionResponse,
)

from app.services.recovery_context_service import (
    recovery_context_service,
)


logger = logging.getLogger(__name__)


class RecoveryDecisionService:

    @staticmethod
    def calculate_latency(
        started_at: float,
    ) -> float:

        return max(
            0.0,
            (time.perf_counter() - started_at)
            * 1000,
        )

    @staticmethod
    def validate_serialization(
        response: RecoveryDecisionResponse,
    ) -> RecoveryDecisionResponse:

        json.dumps(
            response.model_dump(mode="json"),
            allow_nan=False,
        )

        return response

    def build_safety_decision(
        self,
        eligibility: RecoveryEligibilityResult,
        *,
        started_at: float,
        failure_reason: str | None = None,
    ) -> RecoveryDecisionResponse:

        terminal = (
            eligibility.eligibility_status
            == "TERMINAL"
        )

        reasons = list(
            eligibility.block_reasons
        )

        if failure_reason:

            reasons.append(failure_reason)

        reasons = list(dict.fromkeys(reasons))

        if terminal:

            selected_action = "STOP_RETRY"

            decision_status = "STOP_RETRY"

            summary = (
                "Recovery stopped because the payment "
                "or associated order is terminal."
            )

        else:

            selected_action = "MANUAL_REVIEW"

            decision_status = (
                "DECISION_FAILED"
                if failure_reason
                else "MANUAL_REVIEW_REQUIRED"
            )

            summary = (
                "Recovery requires manual review. "
                "No payment execution is authorized."
            )

        if not reasons:

            reasons.append(
                "RECOVERY_POLICY_EVALUATION_NOT_AVAILABLE"
            )

        response = RecoveryDecisionResponse(
            decision_id=uuid4(),
            payment_id=eligibility.payment_id,
            order_id=eligibility.order_id,
            prediction_id=eligibility.prediction_id,
            decision_source="DATABASE",
            decision_status=decision_status,
            eligibility_status=(
                "TERMINAL"
                if terminal
                else "BLOCKED"
            ),
            selected_action=selected_action,
            selection_method="SAFETY_ROUTING",
            eligible_actions=[selected_action],
            excluded_actions=(
                eligibility.excluded_actions
            ),
            diagnosis_status=(
                eligibility.diagnosis_status
            ),
            payment_amount_paise=(
                eligibility.payment_amount_paise
            ),
            outstanding_amount_paise=(
                eligibility.outstanding_amount_paise
            ),
            currency=eligibility.currency,
            explanation=RecoveryDecisionExplanation(
                summary=summary,
                selection_reason="; ".join(reasons),
                block_reasons=reasons,
                excluded_actions=(
                    eligibility.excluded_actions
                ),
            ),
            latency_ms=self.calculate_latency(
                started_at
            ),
            created_at=datetime.now(timezone.utc),
        )

        return self.validate_serialization(
            response
        )

    async def decide_payment(
        self,
        session: AsyncSession,
        *,
        payment_id: str,
    ) -> RecoveryDecisionResponse:

        started_at = time.perf_counter()

        eligibility = (
            await recovery_context_service.prepare_context(
                session,
                payment_id=payment_id,
            )
        )

        if (
            eligibility.eligibility_status
            != "ELIGIBLE"
            or eligibility.policy_evaluation_allowed
            is not True
        ):

            return self.build_safety_decision(
                eligibility,
                started_at=started_at,
            )

        # Live policy state and trusted operational
        # authorization are not integrated yet.

        return self.build_safety_decision(
            eligibility,
            started_at=started_at,
            failure_reason=(
                "LIVE_POLICY_EVALUATION_NOT_ENABLED"
            ),
        )

    def simulate_decision(
        self,
        *,
        diagnosis_payload: dict[str, Any],
        payment_context: dict[str, Any],
        operational_context: dict[str, Any],
        policy_state: dict[str, Any],
        seed: int = 42,
    ) -> RecoveryDecisionResponse:

        started_at = time.perf_counter()

        from app.recovery.policy_loader import (
            require_linux_runtime,
        )

        require_linux_runtime()

        import numpy as np

        from app.recovery.recovery_policy import (
            make_recovery_decision,
            validate_recovery_response,
        )

        from app.recovery.posterior_state import (
            validate_policy_state,
        )

        from app.recovery.thompson_sampling import (
            validate_selection_response,
        )

        from app.recovery.action_space import (
            LEARNABLE_ACTIONS,
        )

        from app.recovery.safety_policy import (
            evaluate_safety,
        )

        from app.recovery.context_builder import (
            build_context,
        )

        if type(seed) is not int or seed < 0:

            raise ValueError(
                "Invalid simulation seed."
            )

        validate_policy_state(policy_state)

        working_state = deepcopy(policy_state)

        diagnosis = deepcopy(diagnosis_payload)

        context_input = deepcopy(payment_context)

        operation = deepcopy(operational_context)

        decision_id = uuid4()

        amount = context_input["amount"]

        if (
            type(amount) not in (int, float)
            or not np.isfinite(amount)
            or amount <= 0
        ):

            raise ValueError(
                "Invalid simulation payment amount."
            )

        amount_paise = round(amount * 100)

        if amount_paise <= 0:

            raise ValueError(
                "Invalid simulation amount in paise."
            )

        safety = evaluate_safety(
            diagnosis,
            operation,
        )

        raw = make_recovery_decision(
            diagnosis_payload=diagnosis,
            payment_context=context_input,
            operational_context=operation,
            policy_state=working_state,
            rng=np.random.default_rng(seed),
            decision_id=str(decision_id),
        )

        validate_recovery_response(raw)

        if raw["decision_id"] != str(decision_id):

            raise ValueError(
                "Decision identifier mismatch."
            )

        if (
            raw["simulation_only"] is not True
            or raw["execution_authorized"] is not False
            or raw["automatic_payment_retry_allowed"]
            is not False
        ):

            raise ValueError(
                "Recovery execution safety violation."
            )

        recommended = (
            raw["decision_status"]
            == "RECOVERY_RECOMMENDED"
        )

        selected_action = raw["selected_action"]

        if recommended:

            if (
                safety["routing_status"]
                != "RECOVERY_POLICY_EVALUATION"
                or selected_action not in LEARNABLE_ACTIONS
                or set(raw["eligible_actions"])
                != set(safety["eligible_actions"])
                or raw["excluded_actions"]
                != safety["excluded_actions"]
            ):

                raise ValueError(
                    "Policy eligibility mismatch."
                )

            expected_context = build_context(
                context_input
            )

            if (
                raw["context"]
                != expected_context["context"]
                or raw["context_key"]
                != expected_context["context_key"]
            ):

                raise ValueError(
                    "Policy context mismatch."
                )

            selection = {
                "selected_action": selected_action,
                "selection_method": (
                    raw["selection_method"]
                ),
                "context_key": raw["context_key"],
                "eligible_actions": (
                    raw["eligible_actions"]
                ),
                "sampled_probability": (
                    raw["sampled_probability"]
                ),
                "posterior_mean": (
                    raw["posterior_mean"]
                ),
                "action_scores": raw["action_scores"],
                "automatic_payment_retry_allowed": False,
            }

            validate_selection_response(
                selection
            )

            decision_status = "RECOVERY_RECOMMENDED"

            eligibility_status = "ELIGIBLE"

            summary = (
                f"{selected_action} was selected by "
                "the existing contextual Thompson "
                "Sampling policy for simulation only."
            )

        elif selected_action == "STOP_RETRY":

            decision_status = "STOP_RETRY"

            eligibility_status = "TERMINAL"

            summary = (
                "The recovery safety policy "
                "recommended stopping recovery."
            )

        elif selected_action == "MANUAL_REVIEW":

            decision_status = (
                "DECISION_FAILED"
                if raw.get("reason")
                == "RECOVERY_DECISION_FAILED"
                else "MANUAL_REVIEW_REQUIRED"
            )

            eligibility_status = "BLOCKED"

            summary = (
                "The recovery safety policy "
                "requires manual review."
            )

        else:

            raise ValueError(
                "Unsupported safety decision."
            )

        excluded_actions = raw.get(
            "excluded_actions",
            {},
        )

        response = RecoveryDecisionResponse(
            decision_id=decision_id,
            payment_id="pay_controlled_simulation",
            decision_source="CONTROLLED_SIMULATION",
            decision_status=decision_status,
            eligibility_status=eligibility_status,
            selected_action=selected_action,
            selection_method=raw["selection_method"],
            eligible_actions=raw["eligible_actions"],
            excluded_actions=excluded_actions,
            policy_version=raw.get("policy_version"),
            model_version=raw.get("model_version"),
            predicted_cause=diagnosis.get(
                "predicted_cause"
            ),
            diagnosis_status=diagnosis.get(
                "diagnosis_status"
            ),
            diagnosis_confidence=diagnosis.get(
                "confidence"
            ),
            payment_amount_paise=amount_paise,
            outstanding_amount_paise=amount_paise,
            currency="INR",
            context=raw.get("context"),
            context_key=raw.get("context_key"),
            sampled_probability=raw.get(
                "sampled_probability"
            ),
            posterior_mean=raw.get("posterior_mean"),
            action_scores=raw.get(
                "action_scores",
                [],
            ),
            minimum_delay_minutes=raw.get(
                "minimum_delay_minutes"
            ),
            explanation=RecoveryDecisionExplanation(
                summary=summary,
                selection_reason=raw["reason"],
                block_reasons=(
                    []
                    if recommended
                    else [raw["reason"]]
                ),
                excluded_actions=excluded_actions,
            ),
            latency_ms=self.calculate_latency(
                started_at
            ),
            created_at=datetime.now(timezone.utc),
        )

        # The temporary policy state is discarded.
        # No persistent feedback or learning is enabled.

        return self.validate_serialization(
            response
        )


recovery_decision_service = RecoveryDecisionService()