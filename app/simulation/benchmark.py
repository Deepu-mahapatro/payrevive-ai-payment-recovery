
"""Safety-aware recovery strategy benchmarking."""

from collections.abc import Mapping
from copy import deepcopy
from numbers import Integral

import numpy as np
import pandas as pd

from app.recovery.safety_policy import (
    evaluate_safety,
)

from app.recovery.context_builder import (
    build_context,
)

from app.recovery.posterior_state import (
    create_policy_state,
    validate_policy_state,
)

from app.recovery.thompson_sampling import (
    select_action,
)

from app.recovery.feedback import (
    register_decision,
    update_feedback,
)

from app.simulation.outcome_simulator import (
    validate_context,
    validate_seed,
    validate_number,
    simulate_recovery_outcome,
    calculate_simulated_recovery_probability,
)

from app.simulation.baseline_strategies import (
    BENCHMARK_STRATEGIES,
    BASELINE_STRATEGIES,
    ENHANCED_THOMPSON_SAMPLING,
    select_baseline_action,
    validate_rule_preferences,
)

from app.simulation.scenario_manager import (
    ScenarioManager,
)


DEFAULT_SEEDS = tuple(range(42, 52))

DEFAULT_WARMUP_FRACTION = 0.70

SIMULATION_ONLY = True

EXECUTION_AUTHORIZED = False

AUTOMATIC_PAYMENT_RETRY_ALLOWED = False


REQUIRED_EPISODE_COLUMNS = (
    "payment_id",
    "decision_id",
    "payment_method",
    "amount",
    "predicted_cause",
    "diagnosis_confidence",
    "bank_success_rate_1h",
    "customer_success_rate_30d",
    "attempt_number",
    "decision_timestamp",
)


class BenchmarkError(ValueError):
    """Represent invalid benchmark inputs."""


def prepare_benchmark_episodes(episodes):
    """Validate and deduplicate payment episodes."""

    if not isinstance(episodes, pd.DataFrame):
        raise BenchmarkError(
            "Episodes must be a DataFrame."
        )

    missing = (
        set(REQUIRED_EPISODE_COLUMNS)
        - set(episodes.columns)
    )

    if missing:
        raise BenchmarkError(
            f"Missing episode columns: {sorted(missing)}"
        )

    if episodes.empty:
        raise BenchmarkError(
            "Episode dataset is empty."
        )

    prepared = episodes.copy(deep=True)

    if prepared[
        list(REQUIRED_EPISODE_COLUMNS)
    ].isna().any().any():
        raise BenchmarkError(
            "Required episode fields contain missing values."
        )

    for field in (
        "payment_id",
        "decision_id",
        "payment_method",
    ):

        if not prepared[field].map(
            lambda value: (
                isinstance(value, str)
                and bool(value.strip())
            )
        ).all():
            raise BenchmarkError(
                f"Invalid episode field: {field}"
            )

    prepared["decision_timestamp"] = (
        pd.to_datetime(
            prepared["decision_timestamp"],
            utc=True,
            errors="raise",
            format="mixed",
        )
    )

    prepared = (
        prepared.sort_values(
            [
                "decision_timestamp",
                "decision_id",
            ]
        )
        .drop_duplicates(
            subset=["payment_id"],
            keep="first",
        )
        .reset_index(drop=True)
    )

    if prepared["decision_id"].duplicated().any():
        raise BenchmarkError(
            "Duplicate decision identifiers."
        )

    for episode in prepared.to_dict(
        orient="records"
    ):

        validate_context(episode)

        validate_number(
            episode["diagnosis_confidence"],
            "diagnosis_confidence",
            maximum=1,
        )

    if len(prepared) < 2:
        raise BenchmarkError(
            "At least two unique episodes are required."
        )

    return prepared


def split_benchmark_episodes(
    episodes,
    seed,
    warmup_fraction=DEFAULT_WARMUP_FRACTION,
):
    """Create reproducible warmup and evaluation datasets."""

    seed = validate_seed(seed)

    fraction = validate_number(
        warmup_fraction,
        "warmup_fraction",
        maximum=1,
    )

    if not 0 < fraction < 1:
        raise BenchmarkError(
            "Warmup fraction must be between zero and one."
        )

    shuffled = episodes.sample(
        frac=1,
        random_state=seed,
    ).reset_index(drop=True)

    split_index = int(
        len(shuffled) * fraction
    )

    if split_index < 1 or split_index >= len(shuffled):
        raise BenchmarkError(
            "Warmup or evaluation dataset is empty."
        )

    warmup = shuffled.iloc[
        :split_index
    ].copy(deep=True)

    evaluation = shuffled.iloc[
        split_index:
    ].copy(deep=True)

    return warmup, evaluation


def create_simulation_diagnosis(
    episode,
    high_confidence_threshold=0.80,
):
    """Create a synthetic diagnosis for benchmarking."""

    confidence = validate_number(
        episode["diagnosis_confidence"],
        "diagnosis_confidence",
        maximum=1,
    )

    threshold = validate_number(
        high_confidence_threshold,
        "high_confidence_threshold",
        maximum=1,
    )

    accepted = confidence >= threshold

    return {
        "predicted_cause": episode[
            "predicted_cause"
        ],
        "confidence": confidence,
        "confidence_level": (
            "HIGH" if accepted else "LOW"
        ),
        "diagnosis_status": (
            "ACCEPTED"
            if accepted
            else "MANUAL_REVIEW_REQUIRED"
        ),
        "explanation_status": "AVAILABLE",
        "confidence_verified": True,
        "confidence_source": (
            "SYNTHETIC_SIMULATION_FIXTURE"
        ),
        "recovery_policy_allowed": accepted,
        "manual_review_required": not accepted,
        "automatic_payment_retry_allowed": False,
        "simulation_only": True,
    }


def create_simulation_operational_context(
    episode,
):
    """Create simulated operational safety conditions."""

    return {
        "payment_status": "FAILED",
        "amount": float(episode["amount"]),
        "attempt_number": int(
            episode["attempt_number"]
        ),
        "previous_attempt_resolved": True,
        "retry_authorized": True,
        "gateway_retry_allowed": True,
        "customer_contact_allowed": True,
        "bank_available": (
            episode["bank_success_rate_1h"] >= 0.30
        ),
    }


def calculate_expected_regret(
    context,
    selected_action,
    eligible_actions,
    outcome_arguments,
):
    """Calculate regret against the best simulated probability."""

    actions = tuple(
        dict.fromkeys(
            [*eligible_actions, "NO_ACTION"]
        )
    )

    probabilities = {
        action: calculate_simulated_recovery_probability(
            context=context,
            action=action,
            config=outcome_arguments["config"],
            cause_probabilities=outcome_arguments[
                "cause_probabilities"
            ],
        )

        for action in actions
    }

    selected_probability = (
        calculate_simulated_recovery_probability(
            context=context,
            action=selected_action,
            config=outcome_arguments["config"],
            cause_probabilities=outcome_arguments[
                "cause_probabilities"
            ],
        )
    )

    return max(
        0.0,
        max(probabilities.values())
        - selected_probability,
    )


def execute_benchmark_episode(
    episode,
    strategy,
    policy_state,
    rng,
    seed,
    phase,
    outcome_arguments,
    rule_preferences,
    high_confidence_threshold=0.80,
):
    """Execute one synthetic benchmark episode."""

    if strategy not in BENCHMARK_STRATEGIES:
        raise BenchmarkError(
            f"Unsupported strategy: {strategy}"
        )

    context = validate_context(episode)

    context["payment_method"] = episode[
        "payment_method"
    ]

    diagnosis = create_simulation_diagnosis(
        episode,
        high_confidence_threshold,
    )

    operational_context = (
        create_simulation_operational_context(
            episode
        )
    )

    safety = evaluate_safety(
        diagnosis,
        operational_context,
    )

    eligible_actions = list(
        safety["eligible_actions"]
    )

    decision_id = (
        f"{phase}-{seed}-{strategy}-"
        f"{episode['decision_id']}"
    )

    learning_allowed = False

    context_key = None

    if strategy in BASELINE_STRATEGIES:

        decision = select_baseline_action(
            strategy=strategy,
            context=context,
            eligible_actions=eligible_actions,
            rule_preferences=rule_preferences,
        )

        selected_action = decision[
            "selected_action"
        ]

    elif (
        safety["routing_status"]
        != "RECOVERY_POLICY_EVALUATION"
    ):

        selected_action = (
            eligible_actions[0]
            if eligible_actions
            else "NO_ACTION"
        )

    else:

        context_result = build_context(
            context
        )

        context_key = context_result[
            "context_key"
        ]

        selection = select_action(
            context_key=context_key,
            eligible_actions=eligible_actions,
            policy_state=policy_state,
            rng=rng,
        )

        selected_action = selection[
            "selected_action"
        ]

        learning_allowed = True

    safety_violation = (
        selected_action != "NO_ACTION"
        and selected_action not in eligible_actions
    )

    if safety_violation:
        raise BenchmarkError(
            "Ineligible recovery action selected."
        )

    # Share episode identifiers across strategies.
    outcome = simulate_recovery_outcome(
        context=context,
        action=selected_action,
        seed=seed,
        episode_id=(
            f"{phase}-{episode['decision_id']}"
        ),
        **outcome_arguments,
    )

    posterior_updated = False

    if learning_allowed:

        register_decision(
            policy_state,
            {
                "decision_id": decision_id,
                "selected_action": selected_action,
                "eligible_actions": eligible_actions,
                "context_key": context_key,
                "amount": context["amount"],
                "learning_allowed": True,
            },
        )

        feedback = update_feedback(
            policy_state,
            {
                "decision_id": decision_id,
                "recovery_success": outcome[
                    "recovery_success"
                ],
                "recovered_amount": outcome[
                    "recovered_amount"
                ],
                "recovery_cost": outcome[
                    "recovery_cost"
                ],
                "recovery_time_minutes": outcome[
                    "recovery_time_minutes"
                ],
            },
        )

        posterior_updated = feedback[
            "posterior_updated"
        ]

    regret = calculate_expected_regret(
        context=context,
        selected_action=selected_action,
        eligible_actions=eligible_actions,
        outcome_arguments=outcome_arguments,
    )

    return {
        "seed": seed,
        "phase": phase,
        "strategy": strategy,
        "payment_id": episode["payment_id"],
        "decision_id": decision_id,
        "predicted_cause": context[
            "predicted_cause"
        ],
        "amount": context["amount"],
        "selected_action": selected_action,
        "eligible_actions": eligible_actions,
        "safety_routing_status": safety[
            "routing_status"
        ],
        "learning_allowed": learning_allowed,
        "posterior_updated": posterior_updated,
        "expected_regret": regret,
        "safety_violation": safety_violation,
        "simulation_only": True,
        "execution_authorized": False,
        "automatic_payment_retry_allowed": False,
        **outcome,
    }


def calculate_benchmark_metrics(records):
    """Calculate aggregate strategy performance."""

    if not isinstance(records, pd.DataFrame):
        raise BenchmarkError(
            "Benchmark records must be a DataFrame."
        )

    if records.empty:
        raise BenchmarkError(
            "Benchmark records are empty."
        )

    successful = records[
        records["recovery_success"] == 1
    ]

    total_amount = float(
        records["amount"].sum()
    )

    recovered_amount = float(
        records["recovered_amount"].sum()
    )

    total_cost = float(
        records["recovery_cost"].sum()
    )

    return {
        "total_episodes": int(len(records)),
        "successful_recoveries": int(
            len(successful)
        ),
        "failed_recoveries": int(
            len(records) - len(successful)
        ),
        "recovery_rate": float(
            records["recovery_success"].mean()
        ),
        "total_payment_amount": total_amount,
        "total_recovered_amount": recovered_amount,
        "amount_recovery_rate": (
            recovered_amount / total_amount
            if total_amount > 0
            else 0.0
        ),
        "total_recovery_cost": total_cost,
        "net_recovery_value": (
            recovered_amount - total_cost
        ),
        "average_recovery_time_minutes": (
            float(
                successful[
                    "recovery_time_minutes"
                ].mean()
            )
            if not successful.empty
            else None
        ),
        "average_observation_time_minutes": float(
            records[
                "recovery_time_minutes"
            ].mean()
        ),
        "average_reward": float(
            records["reward"].mean()
        ),
        "average_expected_regret": float(
            records["expected_regret"].mean()
        ),
        "learning_updates": int(
            records["posterior_updated"].sum()
        ),
        "manual_review_rate": float(
            records["selected_action"]
            .eq("MANUAL_REVIEW")
            .mean()
        ),
        "no_action_rate": float(
            records["selected_action"]
            .eq("NO_ACTION")
            .mean()
        ),
        "safety_violations": int(
            records["safety_violation"].sum()
        ),
    }


def run_strategy_benchmark(
    warmup,
    evaluation,
    strategy,
    seed,
    outcome_arguments,
    rule_preferences,
    high_confidence_threshold=0.80,
):
    """Run isolated warmup and evaluation phases."""

    policy_state = create_policy_state()

    rng = np.random.default_rng(
        seed + 20000
    )

    records = []

    for phase, episodes in (
        ("warmup", warmup),
        ("evaluation", evaluation),
    ):

        for episode in episodes.to_dict(
            orient="records"
        ):

            result = execute_benchmark_episode(
                episode=episode,
                strategy=strategy,
                policy_state=policy_state,
                rng=rng,
                seed=seed,
                phase=phase,
                outcome_arguments=outcome_arguments,
                rule_preferences=rule_preferences,
                high_confidence_threshold=(
                    high_confidence_threshold
                ),
            )

            records.append(result)

    validate_policy_state(policy_state)

    return {
        "records": pd.DataFrame(records),
        "policy_state": deepcopy(policy_state),
    }


def summarize_benchmark(records):
    """Summarize evaluation performance across seeds."""

    evaluation = records[
        records["phase"] == "evaluation"
    ]

    summaries = []

    for strategy, group in evaluation.groupby(
        "strategy",
        sort=False,
    ):

        summaries.append({
            "strategy": strategy,
            **calculate_benchmark_metrics(group),
        })

    return (
        pd.DataFrame(summaries)
        .sort_values(
            [
                "recovery_rate",
                "net_recovery_value",
                "strategy",
            ],
            ascending=[False, False, True],
        )
        .reset_index(drop=True)
    )


def run_benchmark(
    episodes,
    scenario_manager,
    rule_preferences,
    scenario="baseline",
    seeds=DEFAULT_SEEDS,
    warmup_fraction=DEFAULT_WARMUP_FRACTION,
    high_confidence_threshold=0.80,
):
    """Compare all strategies under shared simulation conditions."""

    if not isinstance(
        scenario_manager,
        ScenarioManager,
    ):
        raise BenchmarkError(
            "A valid ScenarioManager is required."
        )

    rule_preferences = validate_rule_preferences(
        rule_preferences
    )

    if not isinstance(seeds, (list, tuple)):
        raise BenchmarkError(
            "Seeds must be a list or tuple."
        )

    if not seeds:
        raise BenchmarkError(
            "At least one benchmark seed is required."
        )

    seeds = tuple(
        validate_seed(seed)
        for seed in seeds
    )

    if len(set(seeds)) != len(seeds):
        raise BenchmarkError(
            "Duplicate benchmark seeds."
        )

    prepared = prepare_benchmark_episodes(
        episodes
    )

    outcome_arguments = (
        scenario_manager.get_outcome_arguments(
            scenario
        )
    )

    all_records = []

    policy_states = {}

    seed_metrics = []

    for seed in seeds:

        warmup, evaluation = (
            split_benchmark_episodes(
                prepared,
                seed,
                warmup_fraction,
            )
        )

        for strategy in BENCHMARK_STRATEGIES:

            result = run_strategy_benchmark(
                warmup=warmup,
                evaluation=evaluation,
                strategy=strategy,
                seed=seed,
                outcome_arguments=outcome_arguments,
                rule_preferences=rule_preferences,
                high_confidence_threshold=(
                    high_confidence_threshold
                ),
            )

            records = result["records"]

            all_records.append(records)

            policy_states[(seed, strategy)] = (
                result["policy_state"]
            )

            evaluated = records[
                records["phase"] == "evaluation"
            ]

            seed_metrics.append({
                "seed": seed,
                "strategy": strategy,
                **calculate_benchmark_metrics(
                    evaluated
                ),
            })

    records = pd.concat(
        all_records,
        ignore_index=True,
    )

    summary = summarize_benchmark(records)

    return {
        "scenario": scenario,
        "seeds": list(seeds),
        "records": records,
        "seed_metrics": pd.DataFrame(
            seed_metrics
        ),
        "summary": summary,
        "policy_states": policy_states,
        "best_simulated_strategy": str(
            summary.iloc[0]["strategy"]
        ),
        "simulation_only": True,
        "execution_authorized": False,
        "automatic_payment_retry_allowed": False,
        "deployment_status": "NOT_APPROVED",
    }
