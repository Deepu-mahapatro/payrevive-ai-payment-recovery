"""Context-specific automatic Test Mode strategy selection."""

from app.recovery.automatic.policy import (
    RecoveryContext,
    eligible_actions,
    POLICY_VERSION,
)

from app.recovery.automatic.bandit import select_action

from app.recovery.automatic.posterior_repository import (
    AutomaticPosteriorRepository,
)


def amount_bucket(amount_paise: int) -> str:

    if amount_paise <= 50000:
        return "LOW"

    if amount_paise <= 500000:
        return "MEDIUM"

    return "HIGH"


def build_context_key(context, payment_method):

    method = str(payment_method).lower()

    return ":".join([
        context.predicted_cause,
        method,
        amount_bucket(context.outstanding_amount_paise),
    ])


async def decide(
    session,
    context: RecoveryContext,
    workspace_id: str,
    payment_method: str,
):

    actions = eligible_actions(context)

    implemented_actions = {
        "REQUEST_REAUTHENTICATION",
        "REQUEST_ALTERNATIVE_METHOD",
        "MANUAL_REVIEW",
        "STOP_RETRY",
    }

    actions = tuple(
        action for action in actions
        if action in implemented_actions
    )

    if not actions:
        actions = ("MANUAL_REVIEW",)

    context_key = build_context_key(
        context,
        payment_method,
    )

    if len(actions) == 1:

        return {
            "selected_action": actions[0],
            "eligible_actions": list(actions),
            "action_scores": [],
            "context_key": context_key,
            "selection_method": "POLICY",
            "policy_version": POLICY_VERSION,
            "environment": "TEST",
        }

    repository = AutomaticPosteriorRepository(session)

    posteriors = await repository.load(
        workspace_id,
        context_key,
    )

    result = select_action(
        actions,
        posteriors,
    )

    result.update({
        "eligible_actions": list(actions),
        "context_key": context_key,
        "policy_version": POLICY_VERSION,
    })

    return result
