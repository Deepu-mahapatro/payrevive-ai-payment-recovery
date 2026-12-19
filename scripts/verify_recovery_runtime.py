"""Verify recovery runtime, configuration and state isolation."""

import argparse
import hashlib
import json
import platform
import sys

from copy import deepcopy
from pathlib import Path
from unittest.mock import patch


PROJECT_ROOT = Path(__file__).resolve().parents[1]


class VerificationReport:

    def __init__(self):

        self.passed = 0

        self.failed = 0

    def check(self, name, condition):

        if condition:

            self.passed += 1

            print(f"[PASSED] {name}")

        else:

            self.failed += 1

            print(f"[FAILED] {name}")

    def expect_error(
        self,
        name,
        exception_type,
        operation,
    ):

        try:

            operation()

        except exception_type:

            self.check(name, True)

        except Exception as error:

            print(
                f"Unexpected error: "
                f"{type(error).__name__}: {error}"
            )

            self.check(name, False)

        else:

            self.check(name, False)

    def summary(self):

        total = self.passed + self.failed

        print("\n" + "=" * 70)
        print("RECOVERY RUNTIME VERIFICATION SUMMARY")
        print("=" * 70)

        print("Total checks:", total)

        print("Passed:", self.passed)

        print("Failed:", self.failed)

        print("Skipped: 0")

        print(
            "Final status:",
            "PASSED"
            if total > 0 and self.failed == 0
            else "FAILED",
        )

        return (
            0
            if total > 0 and self.failed == 0
            else 1
        )


def artifact_snapshot():

    snapshot = {}

    for path in sorted(
        (PROJECT_ROOT / "artifacts").rglob("*")
    ):

        if not path.is_file():

            continue

        digest = hashlib.sha256()

        with path.open("rb") as file:

            for block in iter(
                lambda: file.read(1024 * 1024),
                b"",
            ):

                digest.update(block)

        snapshot[
            path.relative_to(
                PROJECT_ROOT
            ).as_posix()
        ] = digest.hexdigest()

    return snapshot


def verify_windows(report):

    from app.recovery.runtime import (
        initialize_recovery_runtime,
        get_recovery_runtime_status,
        create_recovery_state,
    )

    from app.recovery.policy_loader import (
        load_recovery_artifacts,
    )

    from app.recovery.policy_registry import (
        get_recovery_policy_registry,
    )

    report.check(
        "Windows environment",
        platform.system() == "Windows",
    )

    status = get_recovery_runtime_status()

    report.check(
        "Recovery runtime initially unloaded",
        status["status"] == "NOT_LOADED",
    )

    report.check(
        "Windows runtime unsupported",
        status["runtime_supported"] is False,
    )

    report.expect_error(
        "Windows initialization blocked",
        RuntimeError,
        initialize_recovery_runtime,
    )

    report.expect_error(
        "Windows artifact loading blocked",
        RuntimeError,
        load_recovery_artifacts,
    )

    report.expect_error(
        "Windows policy state creation blocked",
        RuntimeError,
        create_recovery_state,
    )

    registry = get_recovery_policy_registry()

    report.expect_error(
        "Windows registry loading blocked",
        RuntimeError,
        registry.load,
    )

    report.expect_error(
        "Windows registry reload blocked",
        RuntimeError,
        registry.reload,
    )

    report.check(
        "Registry remains unloaded",
        registry.get_status()["status"]
        == "NOT_LOADED",
    )

    report.check(
        "No recovery artifact loads",
        registry.get_status()["load_count"] == 0,
    )

    report.check(
        "ML runtime not imported",
        "app.ml.runtime" not in sys.modules,
    )

    report.check(
        "Recovery pipeline not imported",
        "app.recovery.recovery_pipeline"
        not in sys.modules,
    )


def verify_linux(report):

    from app.recovery.runtime import (
        initialize_recovery_runtime,
        get_recovery_runtime_status,
        create_recovery_state,
        shutdown_recovery_runtime,
    )

    from app.recovery.policy_registry import (
        get_recovery_policy_registry,
    )

    from app.recovery.policy_loader import (
        RecoveryArtifactError,
        load_manifest,
        validate_pipeline,
        validate_initial_state,
    )

    from app.recovery.posterior_state import (
        create_policy_state,
        validate_policy_state,
    )

    report.check(
        "Linux environment",
        platform.system() == "Linux",
    )

    report.check(
        "Python runtime version",
        sys.version_info[:2] == (3, 13),
    )

    if platform.system() != "Linux":

        return

    before = artifact_snapshot()

    registry = get_recovery_policy_registry()

    try:

        initial = get_recovery_runtime_status()

        report.check(
            "Runtime initially unloaded",
            initial["status"] == "NOT_LOADED",
        )

        report.check(
            "Linux runtime supported",
            initial["runtime_supported"] is True,
        )

        report.expect_error(
            "Unloaded state access rejected",
            RuntimeError,
            registry.create_state,
        )

        report.expect_error(
            "Unloaded artifact access rejected",
            RuntimeError,
            registry.get_artifacts,
        )

        status = initialize_recovery_runtime()

        report.check(
            "Recovery runtime loaded",
            status["status"] == "LOADED",
        )

        report.check(
            "Artifact version",
            status["artifact_version"] == "1.0.0",
        )

        report.check(
            "Model version",
            status["model_version"] == "1.0.0",
        )

        report.check(
            "Policy version",
            status["policy_version"] == "1.0.0",
        )

        report.check(
            "Recovery algorithm",
            status["algorithm"]
            == "CONTEXT_AWARE_ENHANCED_THOMPSON_SAMPLING",
        )

        report.check(
            "Recovery actions",
            status["number_of_actions"] == 8,
        )

        report.check(
            "Learnable actions",
            status["number_of_learnable_actions"] == 6,
        )

        report.check(
            "Failure classes",
            status["number_of_classes"] == 7,
        )

        report.check(
            "Configuration count",
            status["number_of_configurations"] == 7,
        )

        report.check(
            "Simulation restriction",
            status["simulation_only"] is True,
        )

        report.check(
            "Execution disabled",
            status["execution_authorized"] is False,
        )

        report.check(
            "Automatic retry disabled",
            status["automatic_payment_retry_allowed"]
            is False,
        )

        report.check(
            "Deployment not approved",
            status["deployment_status"]
            == "NOT_APPROVED",
        )

        report.check(
            "First load count",
            status["load_count"] == 1,
        )

        repeated = initialize_recovery_runtime()

        report.check(
            "Repeated initialization is idempotent",
            repeated["load_count"] == 1,
        )

        report.check(
            "Original load timestamp preserved",
            repeated["loaded_at"] == status["loaded_at"],
        )

        artifacts = registry.get_artifacts()

        report.check(
            "Artifact metadata accessible",
            artifacts.policy_version == "1.0.0",
        )

        report.check(
            "Initial state matches existing engine",
            artifacts.initial_state == create_policy_state(),
        )

        state_one = create_recovery_state()

        state_two = create_recovery_state()

        validate_policy_state(
            state_one,
            deep=True,
        )

        validate_policy_state(
            state_two,
            deep=True,
        )

        report.check(
            "Both states valid",
            state_one == state_two,
        )

        report.check(
            "Independent state objects",
            state_one is not state_two,
        )

        report.check(
            "Independent posterior containers",
            state_one["posteriors"]
            is not state_two["posteriors"],
        )

        report.check(
            "Independent pending decision containers",
            state_one["pending_decisions"]
            is not state_two["pending_decisions"],
        )

        state_one["posteriors"]["isolation_probe"] = {}

        report.check(
            "State mutation isolated",
            "isolation_probe"
            not in state_two["posteriors"],
        )

        report.check(
            "Registry initial state remains clean",
            registry.create_state()
            == create_policy_state(),
        )

        artifacts.initial_state["total_decisions"] = 999

        report.check(
            "Returned artifact state is isolated",
            registry.get_artifacts()
            .initial_state["total_decisions"] == 0,
        )

        config_name = "recovery_policy_config"

        configuration = registry.get_configuration(
            config_name
        )

        original = deepcopy(configuration)

        configuration["isolation_probe"] = True

        report.check(
            "Configuration mutation isolated",
            registry.get_configuration(config_name)
            == original,
        )

        report.expect_error(
            "Unknown configuration rejected",
            KeyError,
            lambda: registry.get_configuration(
                "unknown_configuration"
            ),
        )

        report.expect_error(
            "Invalid pipeline rejected",
            RecoveryArtifactError,
            lambda: validate_pipeline({}),
        )

        invalid_state = create_policy_state()

        invalid_state["total_decisions"] = -1

        report.expect_error(
            "Invalid initial state rejected",
            ValueError,
            lambda: validate_initial_state(
                invalid_state
            ),
        )

        with patch(
            "app.recovery.policy_loader."
            "calculate_checksum",
            return_value="invalid-checksum",
        ):

            report.expect_error(
                "Invalid manifest checksum rejected",
                RecoveryArtifactError,
                load_manifest,
            )

        with patch(
            "app.recovery.policy_registry."
            "load_recovery_artifacts",
            side_effect=RecoveryArtifactError(
                "Controlled reload failure"
            ),
        ):

            report.expect_error(
                "Failed reload rejected",
                RecoveryArtifactError,
                registry.reload,
            )

        report.check(
            "Previous valid policy preserved",
            registry.get_status()["status"] == "LOADED",
        )

        report.check(
            "Failed reload does not increment count",
            registry.get_status()["load_count"] == 1,
        )

        registry.reload()

        reloaded = registry.get_status()

        report.check(
            "Successful policy reload",
            reloaded["status"] == "LOADED",
        )

        report.check(
            "Reload count incremented",
            reloaded["load_count"] == 2,
        )

        report.check(
            "Reloaded initial state remains clean",
            registry.create_state()
            == create_policy_state(),
        )

        report.check(
            "Runtime status JSON serializable",
            bool(
                json.dumps(
                    reloaded,
                    allow_nan=False,
                )
            ),
        )

        print("\nRECOVERY RUNTIME STATUS")

        print(
            json.dumps(
                reloaded,
                indent=4,
            )
        )

    finally:

        shutdown_recovery_runtime()

        report.check(
            "Runtime shutdown",
            registry.get_status()["status"]
            == "NOT_LOADED",
        )

        report.expect_error(
            "State access after shutdown rejected",
            RuntimeError,
            registry.create_state,
        )

        after = artifact_snapshot()

        report.check(
            "Original artifacts unchanged",
            before == after,
        )


def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--mode",
        required=True,
        choices=("windows", "linux"),
    )

    args = parser.parse_args()

    report = VerificationReport()

    try:

        if args.mode == "windows":

            verify_windows(report)

        else:

            verify_linux(report)

    except Exception as error:

        print(
            f"\nVerification error: "
            f"{type(error).__name__}: {error}"
        )

        report.check(
            "Verification execution",
            False,
        )

    return report.summary()


if __name__ == "__main__":

    raise SystemExit(main())