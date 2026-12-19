
"""Verify the local ML development environment."""

import sys
import json
import importlib
import importlib.metadata
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]

# Resolve the platform-specific virtual environment
if sys.platform == "win32":
    VENV_PATH = ROOT / ".venv"

elif sys.platform.startswith("linux"):
    VENV_PATH = Path.home() / ".venvs" / "ai-payment-recovery"

else:
    raise RuntimeError(f"Unsupported platform: {sys.platform}")


results = []


def check(name, passed):
    results.append(bool(passed))
    status = "PASSED" if passed else "FAILED"
    print(f"{name:<45} {status}")


print("=" * 65)
print("LOCAL ML ENVIRONMENT VERIFICATION")
print("=" * 65)

print(f"Platform: {sys.platform}")
print(f"Python version: {sys.version.split()[0]}")
print(f"Python executable: {sys.executable}")
print(f"Expected environment: {VENV_PATH}")
print(f"Active environment: {sys.prefix}")
print("-" * 65)

# Verify project environment
check(
    "Virtual environment exists",
    VENV_PATH.is_dir()
    and (VENV_PATH / "pyvenv.cfg").is_file()
)

check(
    "Correct virtual environment",
    sys.prefix != sys.base_prefix
    and Path(sys.prefix).resolve() == VENV_PATH.resolve()
)

check(
    "Python 3.13 compatibility",
    sys.version_info[:2] == (3, 13)
)

check(
    "Migration metadata exists",
    (ROOT / "migration_environment.json").is_file()
)

check(
    "Requirements file exists",
    (ROOT / "requirements.txt").is_file()
)

# Load original dependency versions
metadata = json.loads(
    (ROOT / "migration_environment.json").read_text(
        encoding="utf-8"
    )
)

original = metadata["original_artifact_environment"]

modules = {
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "scikit-learn": "sklearn",
    "xgboost": "xgboost",
    "shap": "shap",
    "joblib": "joblib",
    "cloudpickle": "cloudpickle",
    "matplotlib": "matplotlib",
    "seaborn": "seaborn",
    "ipykernel": "ipykernel",
    "pillow": "PIL",
    "pytest": "pytest"
}

# Verify imports and versions
for package, module in modules.items():
    try:
        importlib.import_module(module)
        installed = importlib.metadata.version(package)

        check(f"{package} import", True)

        if package not in {"ipykernel", "pillow", "pytest"}:
            check(
                f"{package} version compatibility",
                installed == original.get(package)
            )

    except Exception as error:
        check(f"{package} import", False)

        if package not in {"ipykernel", "pillow", "pytest"}:
            check(f"{package} version compatibility", False)

        print(f"Error: {error}")

# Verify dependency consistency
pip_check = subprocess.run(
    [sys.executable, "-m", "pip", "check"],
    capture_output=True,
    text=True
)

check(
    "Dependency consistency",
    pip_check.returncode == 0
)

if pip_check.returncode != 0:
    print(pip_check.stdout)
    print(pip_check.stderr)

# Final summary
total = len(results)
passed = sum(results)
failed = total - passed

print("=" * 65)
print(f"Total checks: {total}")
print(f"Passed checks: {passed}")
print(f"Failed checks: {failed}")

status = "PASSED" if failed == 0 else "FAILED"

print(f"VERIFICATION STATUS: {status}")
print("=" * 65)

sys.exit(0 if failed == 0 else 1)
