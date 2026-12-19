"""Verify controlled Thompson Sampling learning."""

import json
import sys

from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from app.schemas.recovery_learning import (
    ControlledLearningEvent,
    ControlledLearningResult,
    PosteriorState,
)

from app.services.recovery_learning_service import (
    ControlledRecoveryLearningService,
    LearningEventConflictError,
)


ACTIONS = (
    "IMMEDIATE_RETRY",
    "DELAYED_RETRY",
    "REQUEST_REAUTHENTICATION",
    "REQUEST_CORRECTION",
    "NOTIFY_CUSTOMER",
    "ESCALATE_MERCHANT",
    "MANUAL_REVIEW",
    "STOP_RETRY",
)


class Verification:

    def __init__(self):

        self.passed = 0
        self.failed = 0

    def check(
        self,
        condition,
        description,
    ):

        if condition:

            self.passed += 1

            print(f"[PASSED] {description}")

        else:

            self.failed += 1

            print(f"[FAILED] {description}")

    def reject(
        self,
        operation,
        description,
        exceptions=(ValueError, TypeError),
    ):

        try:

            operation()

        except exceptions:

            self.check(True, description)

        else:

            self.check(False, description)

    def summary(self):

        print("\n" + "=" * 70)

        print(
            "RECOVERY LEARNING VERIFICATION SUMMARY"
        )

        print("=" * 70)

        print(
            f"Total checks: {self.passed + self.failed}"
        )

        print(f"Passed: {self.passed}")

        print(f"Failed: {self.failed}")

        print("Skipped: 0")

        print(
            "Final status:",
            "PASSED" if self.failed == 0 else "FAILED",
        )

        return 0 if self.failed == 0 else 1


def make_event(
    action="IMMEDIATE_RETRY",
    reward=1,
):

    return ControlledLearningEvent(
        event_id=uuid4(),
        action=action,
        reward=reward,
    )


def verify_initial_state(report):

    print("\nINITIAL POSTERIOR VERIFICATION")

    service = ControlledRecoveryLearningService(
        actions=ACTIONS,
        seed=42,
    )

    states = service.get_all_states()

    report.check(
        len(states) == len(ACTIONS),
        "All configured actions initialized",
    )

    for action, state in states.items():

        report.check(
            state.alpha == 1,
            f"{action}: initial Alpha",
        )

        report.check(
            state.beta == 1,
            f"{action}: initial Beta",
        )

        report.check(
            state.processed_events == 0,
            f"{action}: initial event count",
        )

        report.check(
            state.expected_success_probability == 0.5,
            f"{action}: initial expected probability",
        )

    report.check(
        service.get_processed_event_count() == 0,
        "Initial event registry is empty",
    )

    report.reject(
        lambda: ControlledRecoveryLearningService(
            actions=()
        ),
        "Empty action configuration rejected",
    )

    report.reject(
        lambda: ControlledRecoveryLearningService(
            actions=("IMMEDIATE_RETRY", "IMMEDIATE_RETRY")
        ),
        "Duplicate action configuration rejected",
    )


def verify_updates(report):

    print("\nPOSTERIOR UPDATE VERIFICATION")

    service = ControlledRecoveryLearningService(
        actions=ACTIONS,
        seed=42,
    )

    event = make_event(reward=1)

    success = service.apply_event(event=event)

    report.check(
        success.status == "APPLIED",
        "Synthetic success applied",
    )

    report.check(
        success.current_state.alpha == 2,
        "Success increments Alpha",
    )

    report.check(
        success.current_state.beta == 1,
        "Success preserves Beta",
    )

    report.check(
        success.alpha_increment == 1,
        "Success Alpha increment is one",
    )

    report.check(
        success.beta_increment == 0,
        "Success Beta increment is zero",
    )

    failure = service.apply_event(
        event=make_event(reward=0)
    )

    report.check(
        failure.current_state.alpha == 2,
        "Failure preserves Alpha",
    )

    report.check(
        failure.current_state.beta == 2,
        "Failure increments Beta",
    )

    report.check(
        failure.alpha_increment == 0,
        "Failure Alpha increment is zero",
    )

    report.check(
        failure.beta_increment == 1,
        "Failure Beta increment is one",
    )

    for reward in (1, 1, 0, 1):

        service.apply_event(
            event=make_event(reward=reward)
        )

    state = service.get_state(
        "IMMEDIATE_RETRY"
    )

    report.check(
        state.alpha == 5,
        "Accumulated Alpha is correct",
    )

    report.check(
        state.beta == 3,
        "Accumulated Beta is correct",
    )

    report.check(
        state.successes == 4,
        "Success count is correct",
    )

    report.check(
        state.failures == 2,
        "Failure count is correct",
    )

    report.check(
        state.processed_events == 6,
        "Processed event count is correct",
    )

    report.check(
        state.expected_success_probability == 0.625,
        "Posterior expected probability is correct",
    )

    report.check(
        service.get_state(
            "DELAYED_RETRY"
        ).alpha == 1,
        "Other action Alpha remains unchanged",
    )

    report.check(
        service.get_state(
            "DELAYED_RETRY"
        ).beta == 1,
        "Other action Beta remains unchanged",
    )

    report.check(
        ControlledLearningResult.model_validate_json(
            success.model_dump_json()
        ) == success,
        "Learning result JSON round trip",
    )

    print("\nDUPLICATE EVENT VERIFICATION")

    before = service.get_all_states()

    duplicate = service.apply_event(event=event)

    report.check(
        duplicate.status == "DUPLICATE",
        "Duplicate event recognized",
    )

    report.check(
        duplicate.alpha_increment == 0,
        "Duplicate does not increment Alpha",
    )

    report.check(
        duplicate.beta_increment == 0,
        "Duplicate does not increment Beta",
    )

    report.check(
        service.get_all_states() == before,
        "Duplicate preserves posterior state",
    )

    report.check(
        service.get_processed_event_count() == 6,
        "Duplicate preserves event count",
    )

    conflicting_reward = ControlledLearningEvent(
        event_id=event.event_id,
        action=event.action,
        reward=0,
    )

    report.reject(
        lambda: service.apply_event(
            event=conflicting_reward
        ),
        "Conflicting duplicate reward rejected",
        exceptions=(LearningEventConflictError,),
    )

    conflicting_action = ControlledLearningEvent(
        event_id=event.event_id,
        action="DELAYED_RETRY",
        reward=1,
    )

    report.reject(
        lambda: service.apply_event(
            event=conflicting_action
        ),
        "Conflicting duplicate action rejected",
        exceptions=(LearningEventConflictError,),
    )

    report.check(
        service.get_all_states() == before,
        "Conflicting events preserve posterior state",
    )

    print("\nCONTROLLED POSTERIOR DETAILS")

    print(
        json.dumps(
            {
                **state.model_dump(),
                "expected_success_probability":
                    state.expected_success_probability,
            },
            indent=4,
        )
    )


def verify_safety(report):

    print("\nLEARNING SAFETY VERIFICATION")

    service = ControlledRecoveryLearningService(
        actions=ACTIONS,
        seed=42,
    )

    event = make_event()

    payload = event.model_dump()

    invalid_fields = (
        ("reward", -1),
        ("reward", 2),
        ("reward", True),
        ("reward", "1"),
        ("reward", None),
        ("source", "DATABASE"),
        ("source", "PRODUCTION"),
        ("simulation_only", False),
        ("simulation_only", 1),
        ("live_learning_allowed", True),
        ("live_learning_allowed", 0),
        ("deployment_status", "APPROVED"),
        ("event_id", "invalid"),
        ("action", "invalid action"),
        ("execution_authorized", True),
        ("posterior_updated", True),
    )

    for field, value in invalid_fields:

        report.reject(
            lambda: ControlledLearningEvent.model_validate(
                {
                    **payload,
                    field: value,
                }
            ),
            f"Unsafe event rejected: {field}={value}",
        )

    report.reject(
        lambda: service.apply_event(
            event={
                "outcome_status": "STOPPED",
                "reward": None,
            }
        ),
        "Stored stopped feedback rejected",
    )

    report.reject(
        lambda: service.apply_event(
            event={
                "outcome_status": "BLOCKED",
                "reward": None,
            }
        ),
        "Stored blocked feedback rejected",
    )

    report.reject(
        lambda: service.apply_event(
            event=make_event(
                action="UNKNOWN_ACTION"
            )
        ),
        "Unknown learning action rejected",
    )

    report.reject(
        lambda: PosteriorState(
            action="IMMEDIATE_RETRY",
            alpha=0,
        ),
        "Invalid Alpha rejected",
    )

    report.reject(
        lambda: PosteriorState(
            action="IMMEDIATE_RETRY",
            beta=0,
        ),
        "Invalid Beta rejected",
    )

    report.reject(
        lambda: PosteriorState(
            action="IMMEDIATE_RETRY",
            alpha=5,
            successes=0,
        ),
        "Inconsistent posterior rejected",
    )

    report.check(
        service.get_processed_event_count() == 0,
        "Rejected events never enter event registry",
    )

    result = service.apply_event(event=event)

    report.check(
        result.simulation_only is True,
        "Controlled simulation remains enabled",
    )

    report.check(
        result.live_learning_allowed is False,
        "Live learning remains disabled",
    )

    report.check(
        result.production_posterior_updated is False,
        "Production posterior remains untouched",
    )

    report.check(
        result.deployment_status == "NOT_APPROVED",
        "Deployment remains unapproved",
    )

    report.check(
        result.learning_mode == "CONTROLLED_SIMULATION",
        "Learning mode remains controlled",
    )


def verify_sampling(report):

    print("\nTHOMPSON SAMPLING VERIFICATION")

    service = ControlledRecoveryLearningService(
        actions=ACTIONS,
        seed=42,
    )

    for _ in range(20):

        service.apply_event(
            event=make_event(
                action="IMMEDIATE_RETRY",
                reward=1,
            )
        )

        service.apply_event(
            event=make_event(
                action="DELAYED_RETRY",
                reward=0,
            )
        )

    before = service.get_all_states()

    samples = service.sample_all_actions()

    report.check(
        set(samples) == set(ACTIONS),
        "All actions receive Beta samples",
    )

    report.check(
        all(
            0.0 <= sample <= 1.0
            for sample in samples.values()
        ),
        "All samples are valid probabilities",
    )

    selections = {
        action: 0
        for action in ACTIONS
    }

    for _ in range(5000):

        action = service.select_action()

        selections[action] += 1

    report.check(
        sum(selections.values()) == 5000,
        "All sampling selections completed",
    )

    report.check(
        selections["IMMEDIATE_RETRY"]
        > selections["DELAYED_RETRY"],
        "Successful action preferred over failed action",
    )

    report.check(
        max(
            selections,
            key=selections.__getitem__,
        ) == "IMMEDIATE_RETRY",
        "Highest-performing action selected most often",
    )

    report.check(
        service.get_all_states() == before,
        "Sampling does not modify posterior state",
    )

    report.check(
        service.get_processed_event_count() == 40,
        "Sampling does not create learning events",
    )

    print("\nSAMPLING DISTRIBUTION")

    print(
        json.dumps(
            selections,
            indent=4,
        )
    )


def verify_concurrency(report):

    print("\nCONCURRENT LEARNING VERIFICATION")

    service = ControlledRecoveryLearningService(
        actions=ACTIONS,
        seed=42,
    )

    event = make_event()

    with ThreadPoolExecutor(
        max_workers=8
    ) as executor:

        results = list(
            executor.map(
                lambda _: service.apply_event(
                    event=event
                ),
                range(50),
            )
        )

    applied = sum(
        result.status == "APPLIED"
        for result in results
    )

    duplicates = sum(
        result.status == "DUPLICATE"
        for result in results
    )

    report.check(
        applied == 1,
        "Concurrent duplicate applied exactly once",
    )

    report.check(
        duplicates == 49,
        "Concurrent duplicates correctly ignored",
    )

    report.check(
        service.get_state(
            "IMMEDIATE_RETRY"
        ).alpha == 2,
        "Concurrent duplicates preserve Alpha",
    )

    report.check(
        service.get_processed_event_count() == 1,
        "Concurrent duplicate registry is correct",
    )

    events = [
        make_event(reward=index % 2)
        for index in range(100)
    ]

    with ThreadPoolExecutor(
        max_workers=8
    ) as executor:

        results = list(
            executor.map(
                lambda item: service.apply_event(
                    event=item
                ),
                events,
            )
        )

    state = service.get_state(
        "IMMEDIATE_RETRY"
    )

    report.check(
        all(
            result.status == "APPLIED"
            for result in results
        ),
        "All unique concurrent events applied",
    )

    report.check(
        state.alpha == 52,
        "Concurrent Alpha updates are correct",
    )

    report.check(
        state.beta == 51,
        "Concurrent Beta updates are correct",
    )

    report.check(
        state.processed_events == 101,
        "No concurrent learning updates lost",
    )

    report.check(
        service.get_processed_event_count() == 101,
        "Concurrent event registry is consistent",
    )


def verify_isolation(report):

    print("\nLEARNING ISOLATION VERIFICATION")

    first = ControlledRecoveryLearningService(
        actions=ACTIONS
    )

    second = ControlledRecoveryLearningService(
        actions=ACTIONS
    )

    first.apply_event(
        event=make_event()
    )

    report.check(
        first.get_state(
            "IMMEDIATE_RETRY"
        ).alpha == 2,
        "First learning instance updated",
    )

    report.check(
        second.get_state(
            "IMMEDIATE_RETRY"
        ).alpha == 1,
        "Independent instance remains unchanged",
    )

    report.check(
        second.get_processed_event_count() == 0,
        "Independent event registry remains empty",
    )

    report.reject(
        lambda: setattr(
            first.get_state("IMMEDIATE_RETRY"),
            "alpha",
            100,
        ),
        "Posterior state is immutable",
    )

    report.reject(
        lambda: setattr(
            make_event(),
            "reward",
            0,
        ),
        "Learning event is immutable",
    )

    snapshot = first.get_all_states()

    snapshot.clear()

    report.check(
        len(first.get_all_states()) == len(ACTIONS),
        "External snapshot cannot remove internal states",
    )


def main():

    report = Verification()

    try:

        verify_initial_state(report)

        verify_updates(report)

        verify_safety(report)

        verify_sampling(report)

        verify_concurrency(report)

        verify_isolation(report)

    except Exception as error:

        report.check(
            False,
            f"Unexpected verification error: {error}",
        )

    return report.summary()


if __name__ == "__main__":

    sys.exit(main())