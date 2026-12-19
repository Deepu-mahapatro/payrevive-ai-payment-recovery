from pathlib import Path

# Resolve project root
PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Main directories
DATA_DIR = PROJECT_ROOT / "data"
NOTEBOOKS_DIR = PROJECT_ROOT / "notebooks"
ARTIFACTS_DIR = PROJECT_ROOT / "artifacts"

# Data directories
RAW_DIR = DATA_DIR / "raw"
PROCESSED_DIR = DATA_DIR / "processed"
TRAIN_DIR = DATA_DIR / "train"
VALIDATION_DIR = DATA_DIR / "validation"
TEST_DIR = DATA_DIR / "test"
SHIFTED_DIR = DATA_DIR / "shifted"
RECOVERY_DIR = DATA_DIR / "recovery"

# Artifact directories
MODELS_DIR = ARTIFACTS_DIR / "models"
PREPROCESSORS_DIR = ARTIFACTS_DIR / "preprocessors"
CALIBRATION_DIR = ARTIFACTS_DIR / "calibration"
METRICS_DIR = ARTIFACTS_DIR / "metrics"
PLOTS_DIR = ARTIFACTS_DIR / "plots"
METADATA_DIR = ARTIFACTS_DIR / "metadata"

# Verify paths
required_paths = {
    "Project": PROJECT_ROOT,
    "Data": DATA_DIR,
    "Notebooks": NOTEBOOKS_DIR,
    "Artifacts": ARTIFACTS_DIR,
    "Raw": RAW_DIR,
    "Processed": PROCESSED_DIR,
    "Train": TRAIN_DIR,
    "Validation": VALIDATION_DIR,
    "Test": TEST_DIR,
    "Shifted": SHIFTED_DIR,
    "Recovery": RECOVERY_DIR,
    "Models": MODELS_DIR,
    "Preprocessors": PREPROCESSORS_DIR,
    "Calibration": CALIBRATION_DIR,
    "Metrics": METRICS_DIR,
    "Plots": PLOTS_DIR,
    "Metadata": METADATA_DIR
}

if __name__ == "__main__":

    print("=" * 65)
    print("LOCAL PROJECT PATH VERIFICATION")
    print("=" * 65)

    failed_checks = 0

    for name, path in required_paths.items():

        available = path.is_dir()
        status = "AVAILABLE" if available else "MISSING"

        print(f"{name:<20} {status}")

        if not available:
            failed_checks += 1

    print("=" * 65)
    print("Project root:", PROJECT_ROOT)
    print("Total checks:", len(required_paths))
    print("Failed checks:", failed_checks)

    if failed_checks:
        raise SystemExit("Path verification failed")

    print("Portable path configuration: VERIFIED")