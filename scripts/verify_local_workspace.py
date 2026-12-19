import json
import shutil
import subprocess
import sys

from pathlib import Path

# Project root
PROJECT_ROOT = Path(__file__).resolve().parents[1]

verification_results = []


def record_check(name, passed):
    verification_results.append({
        "check": name,
        "passed": bool(passed)
    })


# Verify directories
required_directories = [
    "data/raw",
    "data/processed",
    "data/train",
    "data/validation",
    "data/test",
    "data/shifted",
    "data/recovery",
    "notebooks",
    "artifacts/models",
    "artifacts/preprocessors",
    "artifacts/calibration",
    "artifacts/metrics",
    "artifacts/plots",
    "artifacts/metadata",
    "scripts"
]

for directory in required_directories:
    record_check(
        f"Directory: {directory}",
        (PROJECT_ROOT / directory).is_dir()
    )


# Verify notebooks
required_notebooks = [
    "01_data_exploration.ipynb",
    "02_feature_analysis.ipynb",
    "03_model_training.ipynb",
    "04_model_evaluation.ipynb",
    "05_shap_analysis.ipynb",
    "06_confidence_analysis.ipynb",
    "07_recovery_benchmark.ipynb"
]

for notebook in required_notebooks:
    path = PROJECT_ROOT / "notebooks" / notebook

    record_check(
        f"Notebook: {notebook}",
        path.is_file() and path.stat().st_size > 0
    )


# Verify artifacts
required_artifacts = [
    "artifacts/models/selected_model.joblib",
    "artifacts/preprocessors/preprocessor.joblib",
    "artifacts/preprocessors/label_encoder.joblib",
    "artifacts/calibration/selected_calibrator.pkl",
    "artifacts/models/shap_explanation_pipeline.pkl",
    "artifacts/models/recovery_policy_pipeline.pkl",
    "artifacts/models/recovery_initial_state.pkl",
    "artifacts/models/recovery_warmup_states.pkl",
    "artifacts/models/recovery_simulation_states.pkl"
]

for artifact in required_artifacts:
    path = PROJECT_ROOT / artifact

    record_check(
        f"Artifact: {path.name}",
        path.is_file() and path.stat().st_size > 0
    )


# Verify environment metadata
environment_path = PROJECT_ROOT / "migration_environment.json"

environment = {}

try:
    environment = json.loads(
        environment_path.read_text(encoding="utf-8")
    )

    environment_valid = isinstance(environment, dict)

except (OSError, ValueError):
    environment_valid = False

record_check(
    "Migration environment metadata",
    environment_valid
)


# Verify Python compatibility
original_environment = environment.get(
    "original_artifact_environment", {}
)

original_python = original_environment.get("python")

current_python = ".".join(
    map(str, sys.version_info[:3])
)

python_compatible = (
    isinstance(original_python, str)
    and original_python.split(".")[:2]
    == current_python.split(".")[:2]
)

record_check(
    "Python major/minor version compatibility",
    python_compatible
)


# Verify development tools
record_check(
    "Python interpreter",
    Path(sys.executable).is_file()
)

record_check(
    "Pip installation",
    subprocess.run(
        [sys.executable, "-m", "pip", "--version"],
        capture_output=True
    ).returncode == 0
)

record_check(
    "Git installation",
    shutil.which("git") is not None
)

record_check(
    "VS Code command",
    shutil.which("code") is not None
)


# Verify VS Code extensions
required_extensions = [
    "ms-python.python",
    "ms-python.vscode-pylance",
    "ms-toolsai.jupyter"
]

installed_extensions = set()

if shutil.which("code"):
    try:
        result = subprocess.run(
            ["code", "--list-extensions"],
            capture_output=True,
            text=True,
            shell=(sys.platform == "win32"),
            timeout=60
        )

        if result.returncode == 0:
            installed_extensions = {
                line.strip().lower()
                for line in result.stdout.splitlines()
            }

    except (OSError, subprocess.TimeoutExpired):
        pass

for extension in required_extensions:
    record_check(
        f"Extension: {extension}",
        extension in installed_extensions
    )


# Verify portable path script
path_script = (
    PROJECT_ROOT
    / "scripts"
    / "verify_project_paths.py"
)

path_check_passed = (
    path_script.is_file()
    and subprocess.run(
        [sys.executable, str(path_script)],
        capture_output=True
    ).returncode == 0
)

record_check(
    "Portable project path verification",
    path_check_passed
)


# Final verification summary
total_checks = len(verification_results)

passed_checks = sum(
    result["passed"]
    for result in verification_results
)

failed_checks = total_checks - passed_checks

print("=" * 70)
print("STAGE 2 - LOCAL WORKSPACE VERIFICATION")
print("=" * 70)

for result in verification_results:

    status = "PASSED" if result["passed"] else "FAILED"

    print(f"{result['check']:<60} {status}")

print("=" * 70)
print("Project root:", PROJECT_ROOT)
print("Original Python:", original_python)
print("Local Python:", current_python)
print("Total checks:", total_checks)
print("Passed checks:", passed_checks)
print("Failed checks:", failed_checks)

if failed_checks == 0:
    print("Workspace structural verification: PASSED")
else:
    print("Workspace structural verification: FAILED")
    raise SystemExit(1)
    