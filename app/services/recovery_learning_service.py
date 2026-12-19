"""Implement isolated in-memory Thompson Sampling learning."""

from random import Random
from threading import RLock
from uuid import UUID

from app.schemas.recovery_learning import (
    ControlledLearningEvent,
    ControlledLearningResult,
    PosteriorState,
)


class LearningEventConflictError(ValueError):

    """Raised when an event identifier is reused incorrectly."""


class ControlledRecoveryLearningService:

    def __init__(
        self,
        *,
        actions: tuple[str, ...],
        seed: int | None = None,
    ):

        if not actions:

            raise ValueError(
                "At least one learning action is required."
            )

        if len(set(actions)) != len(actions):

            raise ValueError(
                "Duplicate learning actions are not allowed."
            )

        self._states = {
            action: PosteriorState(action=action)
            for action in actions
        }

        self._processed_events: dict[
            UUID,
            ControlledLearningEvent,
        ] = {}

        self._lock = RLock()

        self._random = Random(seed)

    def _require_action(
        self,
        action: str,
    ) -> None:

        if action not in self._states:

            raise ValueError(
                f"Unknown learning action: {action}"
            )

    def get_state(
        self,
        action: str,
    ) -> PosteriorState:

        with self._lock:

            self._require_action(action)

            return self._states[action].model_copy(
                deep=True
            )

    def get_all_states(
        self,
    ) -> dict[str, PosteriorState]:

        with self._lock:

            return {
                action: state.model_copy(deep=True)
                for action, state in self._states.items()
            }

    def get_processed_event_count(self) -> int:

        with self._lock:

            return len(self._processed_events)

    def apply_event(
        self,
        *,
        event: ControlledLearningEvent,
    ) -> ControlledLearningResult:

        if not isinstance(
            event,
            ControlledLearningEvent,
        ):

            raise TypeError(
                "Only controlled synthetic events are accepted."
            )

        event = (
            ControlledLearningEvent.model_validate_json(
                event.model_dump_json()
            )
        )

        with self._lock:

            self._require_action(event.action)

            previous = self._states[event.action]

            existing = self._processed_events.get(
                event.event_id
            )

            if existing is not None:

                if existing != event:

                    raise LearningEventConflictError(
                        "Learning event identity conflict."
                    )

                return ControlledLearningResult(
                    event_id=event.event_id,
                    action=event.action,
                    reward=event.reward,
                    status="DUPLICATE",
                    previous_state=previous,
                    current_state=previous,
                    alpha_increment=0,
                    beta_increment=0,
                )

            alpha_increment = event.reward

            beta_increment = 1 - event.reward

            current = PosteriorState(
                action=event.action,
                alpha=previous.alpha + alpha_increment,
                beta=previous.beta + beta_increment,
                successes=(
                    previous.successes
                    + alpha_increment
                ),
                failures=(
                    previous.failures
                    + beta_increment
                ),
                processed_events=(
                    previous.processed_events + 1
                ),
            )

            result = ControlledLearningResult(
                event_id=event.event_id,
                action=event.action,
                reward=event.reward,
                status="APPLIED",
                previous_state=previous,
                current_state=current,
                alpha_increment=alpha_increment,
                beta_increment=beta_increment,
            )

            self._states[event.action] = current

            self._processed_events[event.event_id] = event

            return result

    def sample_action(
        self,
        action: str,
    ) -> float:

        with self._lock:

            self._require_action(action)

            state = self._states[action]

            return self._random.betavariate(
                state.alpha,
                state.beta,
            )

    def sample_all_actions(
        self,
    ) -> dict[str, float]:

        with self._lock:

            return {
                action: self._random.betavariate(
                    state.alpha,
                    state.beta,
                )
                for action, state in self._states.items()
            }

    def select_action(self) -> str:

        samples = self.sample_all_actions()

        return max(
            samples,
            key=samples.__getitem__,
        )