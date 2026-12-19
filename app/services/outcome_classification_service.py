"""Classify recovery execution outcomes safely."""

from app.core.feedback_policy import feedback_policy

from app.schemas.outcome_classification import (
    OutcomeClassificationRequest,
    OutcomeClassificationResult,
)

from app.schemas.recovery_outcome import (
    OutcomeReason,
    OutcomeSource,
    RecoveryOutcomeStatus,
)


class OutcomeClassificationService:

    def classify(
        self,
        *,
        request: OutcomeClassificationRequest,
    ) -> OutcomeClassificationResult:

        if not isinstance(
            request,
            OutcomeClassificationRequest,
        ):

            raise TypeError(
                "A validated classification request is required."
            )

        # Revalidate to prevent bypass through model_construct
        # or unvalidated model_copy updates.
        request = (
            OutcomeClassificationRequest.model_validate_json(
                request.model_dump_json()
            )
        )

        reasons = []

        if (
            request.outcome_source
            == OutcomeSource.CONTROLLED_SIMULATION
        ):

            outcome_status = (
                RecoveryOutcomeStatus.SIMULATED
            )

            reasons.append(
                OutcomeReason.SIMULATION_ONLY
            )

        elif request.execution_status == "STOPPED":

            outcome_status = (
                RecoveryOutcomeStatus.STOPPED
            )

            reasons.append(
                OutcomeReason.EXECUTION_STOPPED
            )

        elif request.execution_status == "BLOCKED":

            outcome_status = (
                RecoveryOutcomeStatus.BLOCKED
            )

            reasons.append(
                OutcomeReason.EXECUTION_BLOCKED
            )

        else:

            raise ValueError(
                "Unsupported recovery execution status."
            )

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

        if feedback_policy.allows_learning(
            outcome_status=outcome_status.value,
        ):

            raise RuntimeError(
                "Unexpected learning authorization."
            )

        return OutcomeClassificationResult(
            outcome_source=request.outcome_source,
            outcome_status=outcome_status,
            reasons=tuple(reasons),
        )


outcome_classification_service = (
    OutcomeClassificationService()
)