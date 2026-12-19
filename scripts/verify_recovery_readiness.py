"""Verify recovery engine readiness and artifact preservation."""

import hashlib
import importlib
import json
import os
import platform
import subprocess
import sys
import time

from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]

ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"

REPORT_DIR = (
    PROJECT_ROOT
    / "reports"
    / "recovery_readiness"
)


EXPECTED_MODULES = (
    "app.recovery.action_space",
    "app.recovery.context_builder",
    "app.recovery.posterior_state",
    "app.recovery.safety_policy",
    "app.recovery.thompson_sampling",
    "app.recovery.feedback",
    "app.recovery.recovery_policy",
    "app.recovery.recovery_pipeline",
)


EXPECTED_ARTIFACTS = (
    "models/recovery_policy_pipeline.pkl",
    "models/recovery_initial_state.pkl",
    "models/recovery_warmup_states.pkl",
    "models/recovery_simulation_states.pkl",
    "metadata/recovery_action_mapping.json",
    "metadata/recovery_context_config.json",
    "metadata/recovery_policy_config.json",
    "metadata/recovery_safety_policy.json",
    "metadata/recovery_simulation_config.json",
    "metadata/recovery_integration_contract.json",
    "metadata/recovery_metadata.json",
    "metadata/recovery_artifact_manifest.json",
    "metadata/recovery_reload_test_inputs.json",
)


EXPECTED_VERSIONS = {
    "numpy": "2.4.6",
    "pandas": "2.2.3",
    "sklearn": "1.6.1",
    "scipy": "1.16.3",
    "xgboost": "3.4.1",
    "shap": "0.54.1",
    "joblib": "1.6.0",
    "cloudpickle": "3.1.2",
}


RECOVERY_TEST_FILES = (
    "tests/test_action_space.py",
    "tests/test_context_builder.py",
    "tests/test_safety_policy.py",
    "tests/test_posterior_state.py",
    "tests/test_thompson_sampling.py",
    "tests/test_feedback.py",
    "tests/test_adaptive_learning.py",
    "tests/test_recovery_integration.py",
)


class VerificationReport:

    def __init__(self):

        self.results = []

    def check(self, name, condition, detail=""):

        passed = bool(condition)

        self.results.append(
            {
                "name": name,
                "passed": passed,
                "detail": str(detail),
            }
        )

        status = "PASSED" if passed else "FAILED"

        print(f"[{status}] {name}")

        if detail:
            print(f"         {detail}")

        return passed

    def summary(self, duration):

        total = len(self.results)

        passed = sum(
            result["passed"]
            for result in self.results
        )

        failed = total - passed

        status = (
            "PASSED"
            if total > 0 and failed == 0
            else "FAILED"
        )

        summary = {
            "verified_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "platform": platform.system(),
            "python_version": platform.python_version(),
            "total_checks": total,
            "passed_checks": passed,
            "failed_checks": failed,
            "duration_seconds": round(duration, 2),
            "status": status,
            "simulation_only": True,
            "execution_authorized": False,
            "automatic_payment_retry_allowed": False,
            "deployment_status": "NOT_APPROVED",
            "results": self.results,
        }

        report_path = (
            REPORT_DIR
            / "readiness_summary.json"
        )

        report_path.write_text(
            json.dumps(
                summary,
                indent=4,
                allow_nan=False,
            ),
            encoding="utf-8",
        )

        section("RECOVERY READINESS SUMMARY")

        print("Total checks:", total)
        print("Passed checks:", passed)
        print("Failed checks:", failed)
        print("Duration:", f"{duration:.2f} seconds")

        print("Simulation only: True")
        print("Execution authorized: False")
        print("Automatic payment retry allowed: False")
        print("Deployment status: NOT_APPROVED")

        print("Overall status:", status)

        if failed:

            section("FAILED CHECKS")

            for result in self.results:

                if not result["passed"]:

                    print(
                        result["name"],
                        result["detail"],
                    )

        print("\nReport:", report_path)

        return 0 if status == "PASSED" else 1


def section(name):

    print("\n" + "=" * 80)
    print(name)
    print("=" * 80)


def calculate_checksum(path):

    digest = hashlib.sha256()

    with path.open("rb") as file:

        for block in iter(
            lambda: file.read(1024 * 1024),
            b"",
        ):

            digest.update(block)

    return digest.hexdigest()


def capture_artifacts():

    if not ARTIFACTS_DIR.is_dir():

        raise FileNotFoundError(
            ARTIFACTS_DIR
        )

    return {
        path.relative_to(
            PROJECT_ROOT
        ).as_posix(): calculate_checksum(path)

        for path in sorted(
            ARTIFACTS_DIR.rglob("*")
        )

        if path.is_file()
    }


def verify_environment(report):

    section("RUNTIME ENVIRONMENT")

    checks = [
        report.check(
            "Linux runtime",
            platform.system() == "Linux",
            platform.system(),
        ),
        report.check(
            "Python 3.13 runtime",
            sys.version_info[:2] == (3, 13),
            platform.python_version(),
        ),
        report.check(
            "Compatible machine architecture",
            platform.machine() == "x86_64",
            platform.machine(),
        ),
    ]

    if not all(checks):

        return False

    for module_name, expected_version in (
        EXPECTED_VERSIONS.items()
    ):

        try:

            module = importlib.import_module(
                module_name
            )

            actual_version = getattr(
                module,
                "__version__",
                None,
            )

            checks.append(
                report.check(
                    f"{module_name} version",
                    actual_version == expected_version,
                    (
                        f"Expected: {expected_version} | "
                        f"Actual: {actual_version}"
                    ),
                )
            )

        except Exception as error:

            checks.append(
                report.check(
                    f"{module_name} import",
                    False,
                    str(error),
                )
            )

    return all(checks)


def verify_artifact_inventory(report):

    section("RECOVERY ARTIFACT INVENTORY")

    checks = []

    for relative_path in EXPECTED_ARTIFACTS:

        path = ARTIFACTS_DIR / relative_path

        exists = path.is_file()

        size = (
            path.stat().st_size
            if exists
            else 0
        )

        checks.append(
            report.check(
                relative_path,
                exists and size > 0,
                f"Size: {size} bytes",
            )
        )

    return all(checks)


def verify_modules(report):

    section("RECOVERY MODULE IMPORTS")

    checks = []

    for module_name in EXPECTED_MODULES:

        try:

            importlib.import_module(
                module_name
            )

            checks.append(
                report.check(
                    module_name,
                    True,
                )
            )

        except Exception as error:

            checks.append(
                report.check(
                    module_name,
                    False,
                    (
                        f"{type(error).__name__}: "
                        f"{error}"
                    ),
                )
            )

    return all(checks)


def execute_verification(
    report,
    name,
    arguments,
    report_filename,
):

    section(name.upper())

    command = [
        sys.executable,
        "-B",
        "-u",
        *arguments,
    ]

    environment = os.environ.copy()

    existing_path = environment.get(
        "PYTHONPATH"
    )

    python_paths = [
        str(PROJECT_ROOT),
        str(PROJECT_ROOT / "scripts"),
    ]

    if existing_path:

        python_paths.append(
            existing_path
        )

    environment["PYTHONPATH"] = (
        os.pathsep.join(python_paths)
    )

    environment["PYTHONDONTWRITEBYTECODE"] = "1"

    report_path = (
        REPORT_DIR
        / report_filename
    )

    started = time.perf_counter()

    try:

        with report_path.open(
            "w",
            encoding="utf-8",
        ) as output:

            with subprocess.Popen(
                command,
                cwd=PROJECT_ROOT,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            ) as process:

                for line in process.stdout:

                    print(
                        line,
                        end="",
                        flush=True,
                    )

                    output.write(line)
                    output.flush()

                return_code = process.wait()

        duration = (
            time.perf_counter() - started
        )

        return report.check(
            name,
            return_code == 0,
            (
                f"Exit code: {return_code} | "
                f"Duration: {duration:.2f}s | "
                f"Report: {report_filename}"
            ),
        )

    except Exception as error:

        return report.check(
            name,
            False,
            (
                f"{type(error).__name__}: "
                f"{error}"
            ),
        )


def verify_application_safety(report):

    section("APPLICATION SAFETY RESTRICTIONS")

    from app.core.constants import (
        SIMULATION_ONLY,
        EXECUTION_AUTHORIZED,
        AUTOMATIC_PAYMENT_RETRY_ALLOWED,
        DEPLOYMENT_STATUS,
        FAILURE_CAUSES,
    )

    from app.recovery.action_space import (
        RECOVERY_ACTIONS,
    )

    expected_actions = {
        "IMMEDIATE_RETRY",
        "DELAYED_RETRY",
        "REQUEST_REAUTHENTICATION",
        "REQUEST_CORRECTION",
        "NOTIFY_CUSTOMER",
        "ESCALATE_MERCHANT",
        "MANUAL_REVIEW",
        "STOP_RETRY",
    }

    expected_causes = {
        "AUTH_TIMEOUT",
        "BANK_DOWNTIME",
        "INSUFFICIENT_FUNDS",
        "MERCHANT_ERROR",
        "NETWORK_TRANSIENT",
        "PERMANENT_DECLINE",
        "WRONG_CREDENTIALS",
    }

    report.check(
        "Simulation-only restriction",
        SIMULATION_ONLY is True,
    )

    report.check(
        "Execution authorization disabled",
        EXECUTION_AUTHORIZED is False,
    )

    report.check(
        "Automatic payment retry disabled",
        AUTOMATIC_PAYMENT_RETRY_ALLOWED is False,
    )

    report.check(
        "Deployment not approved",
        DEPLOYMENT_STATUS == "NOT_APPROVED",
    )

    report.check(
        "Recovery action mapping",
        (
            len(RECOVERY_ACTIONS) == 8
            and set(RECOVERY_ACTIONS)
            == expected_actions
        ),
    )

    report.check(
        "Failure cause mapping",
        (
            len(FAILURE_CAUSES) == 7
            and set(FAILURE_CAUSES)
            == expected_causes
        ),
    )


def verify_recovery_tests(report):

    section("RECOVERY TEST INVENTORY")

    available = []

    for relative_path in RECOVERY_TEST_FILES:

        path = PROJECT_ROOT / relative_path

        exists = (
            path.is_file()
            and path.stat().st_size > 0
        )

        report.check(
            relative_path,
            exists,
        )

        if exists:

            available.append(
                relative_path
            )

    if len(available) != len(
        RECOVERY_TEST_FILES
    ):

        report.check(
            "Recovery test execution",
            False,
            "Required test files are missing.",
        )

        return False

    return execute_verification(
        report=report,
        name="Recovery automated tests",
        arguments=[
            "-m",
            "pytest",
            *available,
            "-q",
            "--tb=short",
            "-p",
            "no:cacheprovider",
        ],
        report_filename="recovery_tests.txt",
    )


def verify_artifact_preservation(
    report,
    before,
):

    section("ARTIFACT PRESERVATION")

    after = capture_artifacts()

    added = sorted(
        set(after) - set(before)
    )

    removed = sorted(
        set(before) - set(after)
    )

    modified = sorted(
        path
        for path in set(before) & set(after)
        if before[path] != after[path]
    )

    report.check(
        "No artifacts added",
        not added,
        f"Added: {len(added)}",
    )

    report.check(
        "No artifacts removed",
        not removed,
        f"Removed: {len(removed)}",
    )

    report.check(
        "No artifacts modified",
        not modified,
        f"Modified: {len(modified)}",
    )

    report.check(
        "Artifact snapshot unchanged",
        before == after,
        f"Protected files: {len(before)}",
    )

    for category, paths in (
        ("added", added),
        ("removed", removed),
        ("modified", modified),
    ):

        for path in paths:

            print(f"{category}: {path}")

    integrity = {
        "original_files": len(before),
        "final_files": len(after),
        "added": added,
        "removed": removed,
        "modified": modified,
        "unchanged": before == after,
    }

    report_path = (
        REPORT_DIR
        / "artifact_preservation.json"
    )

    report_path.write_text(
        json.dumps(
            integrity,
            indent=4,
        ),
        encoding="utf-8",
    )


def main():

    started = time.perf_counter()

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    report = VerificationReport()

    section("RECOVERY ENGINE READINESS")

    print("Project:", PROJECT_ROOT)
    print("Platform:", platform.system())
    print("Python:", platform.python_version())
    print("Executable:", sys.executable)

    before = None

    try:

        before = capture_artifacts()

        report.check(
            "Artifact snapshot captured",
            bool(before),
            f"Files: {len(before)}",
        )

        environment_ready = (
            verify_environment(report)
        )

        if environment_ready:

            inventory_ready = (
                verify_artifact_inventory(report)
            )

            if inventory_ready:

                integrity_ready = (
                    execute_verification(
                        report=report,
                        name="Original artifact integrity",
                        arguments=[
                            "-m",
                            "scripts.verify_artifact_integrity",
                        ],
                        report_filename=(
                            "artifact_integrity.txt"
                        ),
                    )
                )

                if integrity_ready:

                    modules_ready = (
                        verify_modules(report)
                    )

                    if modules_ready:

                        verify_application_safety(
                            report
                        )

                        execute_verification(
                            report=report,
                            name="Original recovery pipeline",
                            arguments=[
                                "-m",
                                "scripts.verify_recovery_pipeline",
                            ],
                            report_filename=(
                                "recovery_pipeline.txt"
                            ),
                        )

                        verify_recovery_tests(
                            report
                        )

    except Exception as error:

        report.check(
            "Readiness verification execution",
            False,
            (
                f"{type(error).__name__}: "
                f"{error}"
            ),
        )

    finally:

        if before is not None:

            try:

                verify_artifact_preservation(
                    report,
                    before,
                )

            except Exception as error:

                report.check(
                    "Artifact preservation verification",
                    False,
                    str(error),
                )

    duration = (
        time.perf_counter() - started
    )

    return report.summary(duration)


if __name__ == "__main__":

    raise SystemExit(main())