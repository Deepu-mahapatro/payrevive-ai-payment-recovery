"""Verify required datasets and model artifact integrity."""

import json
import hashlib
from pathlib import Path


# Project paths
ROOT = Path(__file__).resolve().parents[1]
META = ROOT / "artifacts" / "metadata"


# Required datasets
REQUIRED_DATASETS = [
    "data/raw/payment_transactions.csv",
    "data/train/payrevive_train.csv",
    "data/test/payrevive_test.csv",
    "data/shifted/shifted_payments.csv",
    "data/recovery/recovery_outcomes.csv",
    "data/processed/X_train.csv",
    "data/processed/y_train.csv",
    "data/processed/X_validation.csv",
    "data/processed/y_validation.csv",
    "data/processed/X_calibration.csv",
    "data/processed/y_calibration.csv"
]


# Required model and calibration artifacts
REQUIRED_ARTIFACTS = [
    "artifacts/models/selected_model.joblib",
    "artifacts/preprocessors/preprocessor.joblib",
    "artifacts/preprocessors/label_encoder.joblib",
    "artifacts/calibration/selected_calibrator.pkl",
    "artifacts/calibration/calibration_config.json",
    "artifacts/calibration/confidence_policy.json",
    "artifacts/models/shap_explanation_pipeline.pkl",
    "artifacts/models/recovery_policy_pipeline.pkl",
    "artifacts/models/recovery_initial_state.pkl",
    "artifacts/models/recovery_warmup_states.pkl",
    "artifacts/models/recovery_simulation_states.pkl"
]


# Required metadata
REQUIRED_METADATA = [
    "feature_metadata.json",
    "label_mapping.json",
    "selected_model_metadata.json",
    "shap_feature_mapping.json",
    "shap_explainability_config.json",
    "shap_artifact_manifest.json",
    "shap_reload_test_inputs.json",
    "recovery_action_mapping.json",
    "recovery_context_config.json",
    "recovery_policy_config.json",
    "recovery_safety_policy.json",
    "recovery_simulation_config.json",
    "recovery_integration_contract.json",
    "recovery_metadata.json",
    "recovery_artifact_manifest.json",
    "recovery_reload_test_inputs.json",
    "notebook_05_summary.json",
    "notebook_07_summary.json"
]


# Manifest configuration
MANIFESTS = [
    {
        "name": "SHAP",
        "manifest": "shap_artifact_manifest.json",
        "summary": "notebook_05_summary.json",
        "expected_entries": 137,
        "expected_hash": (
            "22365f9ce2d031c1b901c39fab9d20b389"
            "c9b332057e9921112846d52307e7d3"
        ),
        "categories": [
            "explainability_artifacts",
            "analysis_reports",
            "visualizations",
            "explainability_metadata",
            "model_dependencies"
        ]
    },
    {
        "name": "RECOVERY",
        "manifest": "recovery_artifact_manifest.json",
        "summary": "notebook_07_summary.json",
        "expected_entries": 268,
        "expected_hash": (
            "34c1bc00a3af51bade375cf2957fcbf158"
            "5c337bbb55ff9594b5453c53629985"
        ),
        "categories": [
            "recovery_artifacts",
            "analysis_reports",
            "visualizations",
            "recovery_metadata",
            "model_dependencies"
        ]
    }
]


def verify_inventory():
    """Verify required datasets, artifacts and metadata."""

    groups = {
        "DATASETS": REQUIRED_DATASETS,
        "MODEL ARTIFACTS": REQUIRED_ARTIFACTS,
        "METADATA": [
            f"artifacts/metadata/{name}"
            for name in REQUIRED_METADATA
        ]
    }

    total = 0
    passed = 0
    failed = []

    print("=" * 90)
    print("DATASET AND ARTIFACT INVENTORY")
    print("=" * 90)

    # Verify required files
    for category, paths in groups.items():

        print(f"\n{category}")
        print("-" * 90)

        for relative_path in paths:

            total += 1
            path = ROOT / relative_path

            exists = path.is_file()
            size = path.stat().st_size if exists else 0

            if exists and size > 0:

                passed += 1
                status = "PASSED"

            else:

                failed.append(relative_path)
                status = "FAILED"

            print(f"{relative_path:<75} {status}")

    # Inventory summary
    print("\n" + "=" * 90)
    print("INVENTORY VERIFICATION SUMMARY")
    print("=" * 90)

    print(f"Total checks: {total}")
    print(f"Passed checks: {passed}")
    print(f"Failed checks: {len(failed)}")

    if failed:

        print("\nMissing or empty files:")

        for path in failed:
            print(f" - {path}")

        print("\nINVENTORY STATUS: FAILED")

        return False

    print("INVENTORY STATUS: COMPLETED")
    print("=" * 90)

    return True


def read_json(path):
    """Read a JSON file."""

    return json.loads(
        path.read_text(encoding="utf-8")
    )


def calculate_checksum(path):
    """Calculate SHA-256 checksum."""

    sha256 = hashlib.sha256()

    with path.open("rb") as file:

        for block in iter(
            lambda: file.read(1024 * 1024),
            b""
        ):
            sha256.update(block)

    return sha256.hexdigest()


def verify_manifest(config):
    """Verify artifact manifest and file checksums."""

    manifest_path = META / config["manifest"]
    summary_path = META / config["summary"]

    manifest = read_json(manifest_path)
    summary = read_json(summary_path)

    print("\n" + "=" * 90)
    print(f"{config['name']} MANIFEST VERIFICATION")
    print("=" * 90)

    # Verify notebook completion
    if summary.get("status") != "COMPLETED":
        raise RuntimeError("Notebook is not completed")

    if summary.get("failed_checks") != 0:
        raise RuntimeError(
            "Notebook verification contains failures"
        )

    # Verify manifest checksum
    expected_hash = config["expected_hash"]
    actual_hash = calculate_checksum(manifest_path)

    if summary.get("artifact_manifest_sha256") != expected_hash:
        raise RuntimeError("Summary checksum mismatch")

    if actual_hash != expected_hash:
        raise RuntimeError("Manifest checksum mismatch")

    print("Manifest checksum: PASSED")

    total = 0
    passed = 0
    failed = []
    verified_paths = set()

    # Verify manifest entries
    for category in config["categories"]:

        entries = manifest[category]

        print(f"\nCATEGORY: {category}")
        print("-" * 90)

        for name, entry in entries.items():

            total += 1

            relative_path = entry["path"]
            path = (ROOT / relative_path).resolve()

            reason = None

            if not path.is_relative_to(ROOT.resolve()):
                reason = "Invalid project path"

            elif not path.is_file():
                reason = "File missing"

            elif path.stat().st_size != entry["size_bytes"]:
                reason = "File size mismatch"

            elif calculate_checksum(path) != entry["sha256"]:
                reason = "SHA-256 mismatch"

            if reason is None:

                passed += 1
                verified_paths.add(path)

                print(f"{name:<65} PASSED")

            else:

                failed.append({
                    "path": relative_path,
                    "reason": reason
                })

                print(f"{name:<65} FAILED")
                print(f"Reason: {reason}")

    # Manifest verification summary
    print("\n" + "-" * 90)

    print(f"Expected entries: {config['expected_entries']}")
    print(f"Total entries: {total}")
    print(f"Passed entries: {passed}")
    print(f"Failed entries: {len(failed)}")

    if total != config["expected_entries"]:
        raise RuntimeError("Manifest entry count mismatch")

    if failed:

        print("\nFAILED ARTIFACTS")

        for item in failed:
            print(f"{item['path']} - {item['reason']}")

        raise RuntimeError(
            f"{config['name']} manifest verification failed"
        )

    print(f"{config['name']} MANIFEST STATUS: VERIFIED")

    return {
        "total": total,
        "passed": passed,
        "failed": len(failed),
        "verified_paths": verified_paths
    }


def verify_integrity():
    """Verify complete artifact integrity."""

    # Verify file inventory
    if not verify_inventory():
        raise RuntimeError("Inventory verification failed")

    total_entries = 0
    passed_entries = 0
    failed_entries = 0
    verified_manifests = 0
    verified_paths = set()

    # Verify all manifests
    for config in MANIFESTS:

        result = verify_manifest(config)

        total_entries += result["total"]
        passed_entries += result["passed"]
        failed_entries += result["failed"]

        verified_paths.update(
            result["verified_paths"]
        )

        verified_manifests += 1

    # Verify essential artifact coverage
    print("\n" + "=" * 90)
    print("ESSENTIAL ARTIFACT COVERAGE")
    print("=" * 90)

    covered = 0
    uncovered = []

    for relative_path in REQUIRED_ARTIFACTS:

        path = (ROOT / relative_path).resolve()

        if path in verified_paths:

            covered += 1
            print(f"{relative_path:<75} PASSED")

        else:

            uncovered.append(relative_path)
            print(f"{relative_path:<75} FAILED")

    # Final verification summary
    print("\n" + "=" * 90)
    print("ARTIFACT INTEGRITY VERIFICATION SUMMARY")
    print("=" * 90)

    print(
        f"Verified manifests: "
        f"{verified_manifests}/{len(MANIFESTS)}"
    )

    print(f"Total manifest entries: {total_entries}")
    print(f"Passed entries: {passed_entries}")
    print(f"Failed entries: {failed_entries}")

    print(f"Unique verified files: {len(verified_paths)}")

    print(
        f"Essential artifact coverage: "
        f"{covered}/{len(REQUIRED_ARTIFACTS)}"
    )

    if uncovered:

        print("\nArtifacts not covered by manifests:")

        for path in uncovered:
            print(f" - {path}")

        raise RuntimeError(
            "Essential artifact coverage failed"
        )

    print("ARTIFACT INTEGRITY STATUS: VERIFIED")
    print("VERIFICATION STATUS: COMPLETED")
    print("=" * 90)

    return verified_paths


if __name__ == "__main__":

    try:
        verify_integrity()

    except Exception as error:

        print(f"\nERROR: {error}")
        print("ARTIFACT INTEGRITY STATUS: FAILED")
        print("VERIFICATION STATUS: FAILED")

        raise SystemExit(1)

    raise SystemExit(0)