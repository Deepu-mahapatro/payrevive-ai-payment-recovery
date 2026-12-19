"""Calculate rewards for verified Test Mode outcomes."""


def calculate_reward(
    *,
    environment: str,
    outcome_verified: bool,
    attribution_verified: bool,
    recovered_amount_paise: int,
    outstanding_amount_paise: int,
    terminal_failure: bool = False,
) -> float | None:

    if environment != "TEST":
        return None

    if not outcome_verified or not attribution_verified:
        return None

    if outstanding_amount_paise <= 0:
        return None

    if not 0 <= recovered_amount_paise <= outstanding_amount_paise:
        raise ValueError("Invalid recovered amount")

    if recovered_amount_paise == 0:
        return 0.0 if terminal_failure else None

    return (
        recovered_amount_paise
        / outstanding_amount_paise
    )
