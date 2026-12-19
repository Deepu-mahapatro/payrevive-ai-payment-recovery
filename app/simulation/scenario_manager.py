
"""Central configuration management for recovery simulations."""

import json

from pathlib import Path
from copy import deepcopy
from collections.abc import Mapping

from app.simulation.transaction_generator import (
    SUPPORTED_SCENARIOS,
)

from app.simulation.outcome_simulator import (
    validate_simulation_config,
    validate_cause_probabilities,
    validate_action_parameters,
)


TRANSACTION_SCENARIOS = tuple(SUPPORTED_SCENARIOS)

SHIFTED_SCENARIOS = (
    "bank_downtime_surge",
    "network_disruption",
    "high_traffic",
    "customer_behavior_shift",
    "salary_window",
)

SIMULATION_SCENARIOS = (
    *TRANSACTION_SCENARIOS,
    *SHIFTED_SCENARIOS,
)

SCENARIO_DESCRIPTIONS = {
    "baseline": "Normal payment conditions",
    "maintenance": "Scheduled bank maintenance",
    "bank_outage": "Bank service disruption",
    "bank_downtime_surge": "Increased bank failures",
    "network_disruption": "Increased network failures",
    "high_traffic": "Heavy transaction load",
    "customer_behavior_shift": "Changed customer behaviour",
    "salary_window": "Salary-related payment behaviour",
}


class ScenarioConfigurationError(ValueError):
    """Represent invalid simulation scenario configuration."""


def validate_scenario(scenario):
    """Validate a supported scenario name."""

    if not isinstance(scenario, str):
        raise ScenarioConfigurationError(
            "Scenario must be a string."
        )

    if scenario not in SIMULATION_SCENARIOS:
        raise ScenarioConfigurationError(
            f"Unsupported scenario: {scenario}"
        )

    return scenario


def list_scenarios():
    """Return available simulation scenarios."""

    return [
        {
            "scenario": scenario,
            "description": SCENARIO_DESCRIPTIONS[scenario],
            "transaction_generation_supported": (
                scenario in TRANSACTION_SCENARIOS
            ),
            "simulation_only": True,
            "execution_authorized": False,
        }

        for scenario in SIMULATION_SCENARIOS
    ]


def load_configuration_file(path):
    """Read an existing JSON configuration."""

    path = Path(path)

    if not path.is_file():
        raise FileNotFoundError(path)

    with path.open(
        "r",
        encoding="utf-8",
    ) as file:

        configuration = json.load(file)

    if not isinstance(configuration, dict):
        raise ScenarioConfigurationError(
            "Configuration must be a JSON object."
        )

    return configuration


class ScenarioManager:
    """Manage isolated and validated simulation configurations."""

    def __init__(
        self,
        base_config,
        cause_probabilities,
        action_parameters,
        scenario_overrides=None,
    ):

        self._base_config = deepcopy(
            validate_simulation_config(base_config)
        )

        validate_cause_probabilities(
            cause_probabilities
        )

        validate_action_parameters(
            action_parameters
        )

        self._cause_probabilities = deepcopy(
            cause_probabilities
        )

        self._action_parameters = deepcopy(
            action_parameters
        )

        self._scenario_overrides = {}

        if scenario_overrides is not None:

            if not isinstance(
                scenario_overrides,
                Mapping,
            ):
                raise ScenarioConfigurationError(
                    "Scenario overrides must be a mapping."
                )

            for scenario, overrides in (
                scenario_overrides.items()
            ):

                self.register_scenario(
                    scenario,
                    overrides,
                )

    def register_scenario(
        self,
        scenario,
        overrides,
    ):
        """Register validated scenario-specific settings."""

        scenario = validate_scenario(scenario)

        if not isinstance(overrides, Mapping):
            raise ScenarioConfigurationError(
                "Scenario overrides must be a mapping."
            )

        unknown_fields = (
            set(overrides) - set(self._base_config)
        )

        if unknown_fields:
            raise ScenarioConfigurationError(
                f"Unknown configuration fields: "
                f"{sorted(unknown_fields)}"
            )

        merged = {
            **self._base_config,
            **overrides,
        }

        validate_simulation_config(merged)

        self._scenario_overrides[scenario] = (
            deepcopy(dict(overrides))
        )

    def get_configuration(self, scenario="baseline"):
        """Return an isolated scenario configuration."""

        scenario = validate_scenario(scenario)

        if (
            scenario != "baseline"
            and scenario not in self._scenario_overrides
        ):
            raise ScenarioConfigurationError(
                f"Scenario configuration not registered: "
                f"{scenario}"
            )

        overrides = self._scenario_overrides.get(
            scenario,
            {},
        )

        config = {
            **self._base_config,
            **overrides,
        }

        return deepcopy(
            validate_simulation_config(config)
        )

    def get_cause_probabilities(self):
        """Return isolated recovery probabilities."""

        return deepcopy(
            self._cause_probabilities
        )

    def get_action_parameters(self):
        """Return isolated action parameters."""

        return deepcopy(
            self._action_parameters
        )

    def get_outcome_arguments(
        self,
        scenario="baseline",
    ):
        """Prepare arguments for the outcome simulator."""

        return {
            "config": self.get_configuration(
                scenario
            ),
            "cause_probabilities": (
                self.get_cause_probabilities()
            ),
            "action_parameters": (
                self.get_action_parameters()
            ),
        }

    def get_registered_scenarios(self):
        """Return scenarios with available configurations."""

        return [
            scenario

            for scenario in SIMULATION_SCENARIOS

            if (
                scenario == "baseline"
                or scenario in self._scenario_overrides
            )
        ]

    def validate_transaction_scenario(
        self,
        scenario,
    ):
        """Check transaction generator compatibility."""

        scenario = validate_scenario(scenario)

        if scenario not in TRANSACTION_SCENARIOS:
            raise ScenarioConfigurationError(
                f"Transaction generation is not "
                f"supported for {scenario}."
            )

        return scenario

    def describe_scenario(
        self,
        scenario="baseline",
    ):
        """Return scenario configuration and capabilities."""

        scenario = validate_scenario(scenario)

        return {
            "scenario": scenario,
            "description": SCENARIO_DESCRIPTIONS[
                scenario
            ],
            "configuration": self.get_configuration(
                scenario
            ),
            "transaction_generation_supported": (
                scenario in TRANSACTION_SCENARIOS
            ),
            "simulation_only": True,
            "automatic_payment_retry_allowed": False,
            "execution_authorized": False,
        }
