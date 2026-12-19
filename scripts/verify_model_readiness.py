
"""Verify complete model readiness for controlled integration."""

import ast
import hashlib
import importlib
import json
import os
import subprocess
import sys
import time

from datetime import datetime, timezone
from pathlib import Path


PROJECT_ROOT = Path(__file__).resolve().parents[1]

REPORT_DIRECTORY = PROJECT_ROOT / "verification_reports"

PROTECTED_DIRECTORIES = (
    "app",
    "data",
    "artifacts",
    "notebooks",
    "scripts",
    "tests",
)

REQUIRED_PACKAGES = (
    "numpy",
    "pandas",
    "sklearn",
    "scipy",
    "xgboost",
    "shap",
    "joblib",
    "cloudpickle",
    "pytest",
    "pytest_cov",
)

REQUIRED_TEST_FILES = (
    "conftest.py",
    "test_environment.py",
    "test_feature_validation.py",
    "test_feature_engineering.py",
    "test_preprocessing.py",
    "test_model_loader.py",
    "test_classifier.py",
    "test_calibration.py",
    "test_confidence_policy.py",
    "test_explainability.py",
    "test_action_space.py",
    "test_safety_policy.py",
    "test_context_builder.py",
    "test_thompson_sampling.py",
    "test_posterior_state.py",
    "test_feedback.py",
    "test_adaptive_learning.py",
    "test_diagnosis_integration.py",
    "test_recovery_integration.py",
    "test_simulation_integration.py",
    "test_standalone_execution.py",
)

REQUIRED_MODULES = (
    "app.core.paths",
    "app.core.constants",
    "app.ml.diagnosis_pipeline",
    "app.recovery.action_space",
    "app.recovery.safety_policy",
    "app.recovery.context_builder",
    "app.recovery.posterior_state",
    "app.recovery.thompson_sampling",
    "app.recovery.feedback",
    "app.recovery.recovery_policy",
    "app.recovery.recovery_pipeline",
    "app.simulation.transaction_generator",
    "app.simulation.failure_simulator",
    "app.simulation.outcome_simulator",
    "app.simulation.scenario_manager",
    "app.simulation.baseline_strategies",
    "app.simulation.benchmark",
)


def print_heading(title):

    print("\n" + "=" * 75)
    print(title)
    print("=" * 75)


def calculate_checksum(path):

    digest = hashlib.sha256()

    with path.open("rb") as file:

        for chunk in iter(
            lambda: file.read(1024 * 1024),
            b"",
        ):

            digest.update(chunk)

    return digest.hexdigest()


def capture_file_integrity():

    checksums = {}

    for directory_name in PROTECTED_DIRECTORIES:

        directory = PROJECT_ROOT / directory_name

        if not directory.is_dir():

            continue

        for path in sorted(directory.rglob("*")):

            if not path.is_file():

                continue

            if "__pycache__" in path.parts:

                continue

            if ".ipynb_checkpoints" in path.parts:

                continue

            if path.suffix in (".pyc", ".pyo"):

                continue

            relative_path = str(
                path.relative_to(PROJECT_ROOT)
            )

            checksums[relative_path] = (
                calculate_checksum(path)
            )

    return checksums


def record_result(results, name, passed, details):

    result = {
        "name": name,
        "passed": bool(passed),
        "status": "PASSED" if passed else "FAILED",
        "details": details,
    }

    results.append(result)

    print(
        f"[{result['status']}] "
        f"{name}: {details}"
    )


def verify_environment(results):

    print_heading("ENVIRONMENT VERIFICATION")

    record_result(
        results,
        "Python version",
        sys.version_info[:2] == (3, 13),
        sys.version.split()[0],
    )

    record_result(
        results,
        "Linux environment",
        sys.platform.startswith("linux"),
        sys.platform,
    )

    record_result(
        results,
        "Virtual environment",
        sys.prefix != sys.base_prefix,
        sys.prefix,
    )

    for package in REQUIRED_PACKAGES:

        try:

            module = importlib.import_module(package)

            version = getattr(
                module,
                "__version__",
                "Installed",
            )

            record_result(
                results,
                package,
                True,
                str(version),
            )

        except Exception as error:

            record_result(
                results,
                package,
                False,
                str(error),
            )


def verify_modules(results):

    print_heading("APPLICATION MODULE VERIFICATION")

    for module_name in REQUIRED_MODULES:

        try:

            importlib.import_module(module_name)

            record_result(
                results,
                module_name,
                True,
                "Import successful",
            )

        except Exception as error:

            record_result(
                results,
                module_name,
                False,
                str(error),
            )


def verify_artifacts(results):

    print_heading("MODEL ARTIFACT VERIFICATION")

    from app.core.paths import (
        MODEL_PATH,
        NATIVE_MODEL_PATH,
        PREPROCESSOR_PATH,
        LABEL_ENCODER_PATH,
        CALIBRATOR_PATH,
        CALIBRATION_CONFIG_PATH,
        CONFIDENCE_POLICY_PATH,
        FEATURE_METADATA_PATH,
        SHAP_PIPELINE_PATH,
        RECOVERY_MANIFEST_PATH,
    )

    artifacts = {
        "Selected model": MODEL_PATH,
        "Native model": NATIVE_MODEL_PATH,
        "Preprocessor": PREPROCESSOR_PATH,
        "Label encoder": LABEL_ENCODER_PATH,
        "Calibrator": CALIBRATOR_PATH,
        "Calibration configuration": CALIBRATION_CONFIG_PATH,
        "Confidence policy": CONFIDENCE_POLICY_PATH,
        "Feature metadata": FEATURE_METADATA_PATH,
        "SHAP pipeline": SHAP_PIPELINE_PATH,
        "Recovery manifest": RECOVERY_MANIFEST_PATH,
    }

    for name, path in artifacts.items():

        exists = (
            path.is_file()
            and path.stat().st_size > 0
        )

        if exists:

            details = (
                f"{path.name} | "
                f"{path.stat().st_size} bytes | "
                f"SHA256={calculate_checksum(path)}"
            )

        else:

            details = f"Missing or empty: {path}"

        record_result(
            results,
            name,
            exists,
            details,
        )


def verify_test_files(results):

    print_heading("TEST FILE VERIFICATION")

    for filename in REQUIRED_TEST_FILES:

        path = PROJECT_ROOT / "tests" / filename

        if not path.is_file():

            record_result(
                results,
                filename,
                False,
                "File missing",
            )

            continue

        try:

            source = path.read_text(
                encoding="utf-8"
            )

            tree = ast.parse(source)

            test_functions = [
                node.name
                for node in ast.walk(tree)
                if isinstance(node, ast.FunctionDef)
                and node.name.startswith("test_")
            ]

            passed = bool(source.strip()) and (
                filename == "conftest.py"
                or bool(test_functions)
            )

            record_result(
                results,
                filename,
                passed,
                (
                    f"Syntax valid | "
                    f"Test functions: "
                    f"{len(test_functions)}"
                ),
            )

        except Exception as error:

            record_result(
                results,
                filename,
                False,
                str(error),
            )


def execute_verification(
    results,
    name,
    arguments,
    report_name,
):

    print_heading(name.upper())

    command = [
        sys.executable,
        "-B",
        "-u",
        *arguments,
    ]

    environment = os.environ.copy()

    python_paths = [
        str(PROJECT_ROOT),
        str(PROJECT_ROOT / "scripts"),
    ]

    existing_path = environment.get("PYTHONPATH")

    if existing_path:

        python_paths.append(existing_path)

    environment["PYTHONPATH"] = os.pathsep.join(
        python_paths
    )

    environment["PYTHONDONTWRITEBYTECODE"] = "1"

    report_path = REPORT_DIRECTORY / report_name

    started = time.perf_counter()

    try:

        with report_path.open(
            "w",
            encoding="utf-8",
        ) as report:

            process = subprocess.Popen(
                command,
                cwd=PROJECT_ROOT,
                env=environment,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )

            for line in process.stdout:

                print(line, end="", flush=True)

                report.write(line)

                report.flush()

            return_code = process.wait()

        duration = time.perf_counter() - started

        record_result(
            results,
            name,
            return_code == 0,
            (
                f"Exit code: {return_code} | "
                f"Duration: {duration:.2f}s | "
                f"Report: {report_name}"
            ),
        )

    except Exception as error:

        record_result(
            results,
            name,
            False,
            str(error),
        )


def verify_original_regressions(results):

    checks = (
        (
            "Local environment regression",
            "scripts.verify_local_environment",
            "final_environment_regression.txt",
        ),
        (
            "Artifact integrity regression",
            "scripts.verify_artifact_integrity",
            "final_artifact_regression.txt",
        ),
        (
            "Model loading regression",
            "scripts.verify_model_loading",
            "final_model_loading_regression.txt",
        ),
        (
            "Diagnosis pipeline regression",
            "scripts.verify_diagnosis_pipeline",
            "final_diagnosis_regression.txt",
        ),
        (
            "Recovery pipeline regression",
            "scripts.verify_recovery_pipeline",
            "final_recovery_regression.txt",
        ),
    )

    for name, module, report in checks:

        execute_verification(
            results,
            name,
            ["-m", module],
            report,
        )


def verify_automated_tests(results):

    execute_verification(
        results,
        "Complete test collection",
        [
            "-m",
            "pytest",
            "tests",
            "--collect-only",
            "-q",
        ],
        "final_test_collection.txt",
    )

    execute_verification(
        results,
        "Complete automated tests and coverage",
        [
            "-m",
            "pytest",
            "tests",
            "-q",
            "--tb=short",
            "--durations=20",
            "--cov=app",
            "--cov-branch",
            "--cov-report=term-missing",
            (
                "--cov-report=html:"
                "verification_reports/final_model_coverage"
            ),
            (
                "--cov-report=json:"
                "verification_reports/final_coverage.json"
            ),
        ],
        "final_automated_tests.txt",
    )


def verify_simulation(results):

    execute_verification(
        results,
        "Complete simulation regression",
        [
            "-m",
            "scripts.verify_simulation_pipeline",
            "--count",
            "10000",
            "--benchmark-limit",
            "200",
            "--seeds",
            *map(str, range(42, 52)),
        ],
        "final_simulation_regression.txt",
    )


def verify_file_integrity(
    results,
    before,
    after,
):

    print_heading("FINAL FILE INTEGRITY")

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

    integrity = {
        "original_files": len(before),
        "final_files": len(after),
        "added_files": added,
        "removed_files": removed,
        "modified_files": modified,
        "unchanged": not (
            added or removed or modified
        ),
    }

    report_path = (
        REPORT_DIRECTORY
        / "final_file_integrity.json"
    )

    report_path.write_text(
        json.dumps(integrity, indent=2),
        encoding="utf-8",
    )

    record_result(
        results,
        "Protected project file integrity",
        integrity["unchanged"],
        (
            f"Added: {len(added)} | "
            f"Removed: {len(removed)} | "
            f"Modified: {len(modified)}"
        ),
    )

    return integrity


def create_final_report(
    results,
    integrity,
    duration,
):

    passed = sum(
        result["passed"]
        for result in results
    )

    failed = len(results) - passed

    automated_checks_passed = (
        failed == 0
        and integrity["unchanged"]
    )

    readiness_status = (
        "AUTOMATED_CHECKS_PASSED_REVIEW_REQUIRED"
        if automated_checks_passed
        else "VERIFICATION_INCOMPLETE"
    )

    summary = {
        "verified_at": datetime.now(
            timezone.utc
        ).isoformat(),
        "total_checks": len(results),
        "passed_checks": passed,
        "failed_checks": failed,
        "duration_seconds": round(duration, 2),
        "automated_checks_passed": automated_checks_passed,
        "file_integrity": integrity,
        "readiness_status": readiness_status,
        "simulation_only": True,
        "execution_authorized": False,
        "automatic_payment_retry_allowed": False,
        "deployment_status": "NOT_APPROVED",
        "outstanding_review": [
            "Exact original notebook function parity",
            "Original full-size benchmark parity",
            "Shifted scenario configuration coverage",
            "Original safety and feedback regression coverage",
            "Performance and latency acceptance criteria",
            "Backend and database integration",
            "Production security and deployment approval",
        ],
        "results": results,
    }

    report_path = (
        REPORT_DIRECTORY
        / "final_model_readiness.json"
    )

    report_path.write_text(
        json.dumps(summary, indent=2),
        encoding="utf-8",
    )

    print_heading("FINAL MODEL READINESS SUMMARY")

    print(f"Total checks: {len(results)}")
    print(f"Passed checks: {passed}")
    print(f"Failed checks: {failed}")
    print(f"Duration: {duration:.2f} seconds")
    print(
        "Protected files unchanged:",
        integrity["unchanged"],
    )
    print(
        "Automated checks passed:",
        automated_checks_passed,
    )
    print(f"Readiness status: {readiness_status}")
    print("Simulation only: True")
    print("Execution authorized: False")
    print("Automatic payment retry allowed: False")
    print("Deployment status: NOT_APPROVED")

    print("\nOutstanding review:")

    for item in summary["outstanding_review"]:

        print(f"- {item}")

    if failed:

        print("\nFailed verification checks:")

        for result in results:

            if not result["passed"]:

                print(
                    f"- {result['name']}: "
                    f"{result['details']}"
                )

    print(f"\nJSON report: {report_path}")

    return automated_checks_passed


def main():

    started = time.perf_counter()

    REPORT_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )

    results = []

    print_heading(
        "ADVANCED AI PAYMENT RECOVERY SYSTEM"
    )

    print("Final model readiness verification")
    print(f"Project root: {PROJECT_ROOT}")
    print(f"Python executable: {sys.executable}")

    before = capture_file_integrity()

    print(
        f"Protected files captured: {len(before)}"
    )

    verification_functions = (
        verify_environment,
        verify_modules,
        verify_artifacts,
        verify_test_files,
        verify_original_regressions,
        verify_automated_tests,
        verify_simulation,
    )

    for function in verification_functions:

        try:

            function(results)

        except Exception as error:

            record_result(
                results,
                function.__name__,
                False,
                str(error),
            )

    after = capture_file_integrity()

    integrity = verify_file_integrity(
        results,
        before,
        after,
    )

    duration = time.perf_counter() - started

    passed = create_final_report(
        results,
        integrity,
        duration,
    )

    return 0 if passed else 1


if __name__ == "__main__":

    raise SystemExit(main())
