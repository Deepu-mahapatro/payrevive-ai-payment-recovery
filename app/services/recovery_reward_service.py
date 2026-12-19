"""Evaluate recovery rewards without enabling live learning."""

from datetime import datetime, timezone
from uuid import NAMESPACE_URL, uuid5

from app.core.feedback_policy import feedback_policy

from app.schemas.recovery_outcome import (
    OutcomeReason,
    RecoveryOutcomeResult,
    RecoveryOutcomeStatus,
)

from app.schemas.recovery_reward import (
    RecoveryRewardResult,
)


class RecoveryRewardService:

    @staticmethod
    def validate_outcome(
        outcome: RecoveryOutcomeResult,
    ) -> RecoveryOutcomeResult:

        if not isinstance(
            outcome,
            RecoveryOutcomeResult,
        ):

            raise TypeError(
                "A validated recovery outcome is required."
            )

        outcome = RecoveryOutcomeResult.model_validate_json(
            outcome.model_dump_json()
        )

        if outcome.outcome_verified:

            raise ValueError(
                "Verified recovery outcomes are not "
                "supported by the current deployment."
            )

        return outcome

    def calculate(
        self,
        *,
        outcome: RecoveryOutcomeResult,
    ) -> RecoveryRewardResult:

        outcome = self.validate_outcome(outcome)

        if feedback_policy.allows_learning(
            outcome_status=outcome.outcome_status.value,
        ):

            raise RuntimeError(
                "Unexpected learning authorization."
            )

        reasons = list(outcome.reasons)

        status_reasons = {
            RecoveryOutcomeStatus.PENDING:
                OutcomeReason.PAYMENT_PENDING,

            RecoveryOutcomeStatus.BLOCKED:
                OutcomeReason.EXECUTION_BLOCKED,

            RecoveryOutcomeStatus.STOPPED:
                OutcomeReason.EXECUTION_STOPPED,

            RecoveryOutcomeStatus.SIMULATED:
                OutcomeReason.SIMULATION_ONLY,

            RecoveryOutcomeStatus.UNKNOWN:
                OutcomeReason.INSUFFICIENT_EVIDENCE,
        }

        status_reason = status_reasons.get(
            outcome.outcome_status
        )

        if status_reason is None:

            raise ValueError(
                "Unsupported recovery outcome."
            )

        reasons.append(status_reason)

        reasons.extend(
            (
                OutcomeReason.EXECUTION_NOT_AUTHORIZED,
                OutcomeReason.EXECUTION_NOT_PERFORMED,
                OutcomeReason.ATTRIBUTION_NOT_VERIFIED,
                OutcomeReason.OUTCOME_NOT_VERIFIED,
                OutcomeReason.LEARNING_DISABLED,
                OutcomeReason.DEPLOYMENT_NOT_APPROVED,
            )
        )

        unique_reasons = tuple(
            dict.fromkeys(reasons)
        )

        reward_id = uuid5(
            NAMESPACE_URL,
            (
                "payment-recovery:reward:"
                f"{outcome.outcome_id}"
            ),
        )

        return RecoveryRewardResult(
            reward_id=reward_id,

            outcome_id=outcome.outcome_id,

            execution_id=outcome.execution_id,

            decision_id=outcome.decision_id,

            payment_id=outcome.payment_id,

            selected_action=outcome.selected_action,

            effective_action=outcome.effective_action,

            outcome_source=outcome.outcome_source,

            outcome_status=outcome.outcome_status,

            reasons=unique_reasons,

            calculated_at=datetime.now(timezone.utc),
        )


recovery_reward_service = RecoveryRewardService()