"""Train, evaluate and calibrate payment diagnosis Model V2."""

import json
import platform
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import sklearn

from sklearn.calibration import CalibratedClassifierCV
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import (
    RandomForestClassifier,
    ExtraTreesClassifier,
)
from sklearn.frozen import FrozenEstimator
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    accuracy_score,
    balanced_accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    log_loss,
    classification_report,
    confusion_matrix,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import (
    OneHotEncoder,
    StandardScaler,
)

from app.features.feature_contract_v2 import (
    CATEGORICAL_FEATURES,
    NUMERIC_FEATURES,
    RAW_FEATURES_V2,
    FAILURE_CLASSES,
    FEATURE_VERSION,
    TARGET_COLUMN,
)

ROOT = Path(__file__).resolve().parents[1]

DATA_DIR = ROOT / "data/v2"
ARTIFACT_DIR = ROOT / "artifacts/v2"
REPORT_DIR = ROOT / "reports/diagnosis"

RANDOM_STATE = 42


def load_split(name):

    frame = pd.read_csv(
        DATA_DIR / f"{name}.csv"
    )

    X = frame[RAW_FEATURES_V2].copy()
    y = frame[TARGET_COLUMN].astype(str)

    return X, y


def build_preprocessor():

    categorical = Pipeline([
        (
            "imputer",
            SimpleImputer(
                strategy="constant",
                fill_value="__missing__",
            ),
        ),
        (
            "encoder",
            OneHotEncoder(
                handle_unknown="ignore",
                sparse_output=False,
            ),
        ),
    ])

    numeric = Pipeline([
        (
            "imputer",
            SimpleImputer(
                strategy="median",
                keep_empty_features=True,
            ),
        ),
        (
            "scaler",
            StandardScaler(),
        ),
    ])

    return ColumnTransformer([
        (
            "categorical",
            categorical,
            CATEGORICAL_FEATURES,
        ),
        (
            "numeric",
            numeric,
            NUMERIC_FEATURES,
        ),
    ])


def get_models():

    return {
        "logistic_regression": LogisticRegression(
            max_iter=2000,
            class_weight="balanced",
            random_state=RANDOM_STATE,
        ),

        "random_forest": RandomForestClassifier(
            n_estimators=200,
            max_depth=14,
            min_samples_leaf=3,
            class_weight="balanced",
            random_state=RANDOM_STATE,
            n_jobs=-1,
        ),

        "extra_trees": ExtraTreesClassifier(
            n_estimators=200,
            max_depth=14,
            min_samples_leaf=3,
            class_weight="balanced",
            random_state=RANDOM_STATE,
            n_jobs=-1,
        ),
    }


def evaluate(model, X, y):

    predicted = model.predict(X)

    probabilities = model.predict_proba(X)

    return {
        "accuracy": float(
            accuracy_score(y, predicted)
        ),
        "balanced_accuracy": float(
            balanced_accuracy_score(y, predicted)
        ),
        "precision_macro": float(
            precision_score(
                y,
                predicted,
                average="macro",
                zero_division=0,
            )
        ),
        "recall_macro": float(
            recall_score(
                y,
                predicted,
                average="macro",
                zero_division=0,
            )
        ),
        "f1_macro": float(
            f1_score(
                y,
                predicted,
                average="macro",
                zero_division=0,
            )
        ),
        "f1_weighted": float(
            f1_score(
                y,
                predicted,
                average="weighted",
                zero_division=0,
            )
        ),
        "log_loss": float(
            log_loss(
                y,
                probabilities,
                labels=model.classes_,
            )
        ),
    }


def main():

    print("=" * 70)
    print("PAYREVIVE - MODEL V2 TRAINING")
    print("=" * 70)

    X_train, y_train = load_split("train")

    X_val, y_val = load_split("validation")

    X_cal, y_cal = load_split("calibration")

    X_test, y_test = load_split("test")

    print("Training samples:", len(X_train))
    print("Validation samples:", len(X_val))
    print("Calibration samples:", len(X_cal))
    print("Testing samples:", len(X_test))

    models = get_models()

    results = {}

    best_name = None
    best_score = -1.0
    best_pipeline = None

    print("\nMODEL COMPARISON")
    print("-" * 70)

    for name, classifier in models.items():

        print(f"\nTraining: {name}")

        pipeline = Pipeline([
            (
                "preprocessor",
                build_preprocessor(),
            ),
            (
                "classifier",
                classifier,
            ),
        ])

        pipeline.fit(X_train, y_train)

        metrics = evaluate(
            pipeline,
            X_val,
            y_val,
        )

        results[name] = metrics

        print(
            "Validation accuracy:",
            round(metrics["accuracy"], 4),
        )

        print(
            "Validation macro F1:",
            round(metrics["f1_macro"], 4),
        )

        if metrics["f1_macro"] > best_score:

            best_score = metrics["f1_macro"]
            best_name = name
            best_pipeline = pipeline

    if best_pipeline is None:
        raise RuntimeError("Model selection failed")

    print("\nSelected model:", best_name)

    # Refit selected configuration using train and validation.
    final_pipeline = Pipeline([
        (
            "preprocessor",
            build_preprocessor(),
        ),
        (
            "classifier",
            get_models()[best_name],
        ),
    ])

    X_fit = pd.concat(
        [X_train, X_val],
        ignore_index=True,
    )

    y_fit = pd.concat(
        [y_train, y_val],
        ignore_index=True,
    )

    final_pipeline.fit(X_fit, y_fit)

    print("\nCALIBRATING SELECTED MODEL")

    calibrated_model = CalibratedClassifierCV(
        estimator=FrozenEstimator(final_pipeline),
        method="sigmoid",
    )

    calibrated_model.fit(X_cal, y_cal)

    raw_metrics = evaluate(
        final_pipeline,
        X_test,
        y_test,
    )

    calibrated_metrics = evaluate(
        calibrated_model,
        X_test,
        y_test,
    )

    probabilities = calibrated_model.predict_proba(
        X_test
    )

    if not np.isfinite(probabilities).all():
        raise RuntimeError("Invalid probabilities")

    if not np.allclose(
        probabilities.sum(axis=1),
        1.0,
    ):
        raise RuntimeError("Probability sum invalid")

    predictions = calibrated_model.predict(
        X_test
    )

    classes = calibrated_model.classes_.tolist()

    if set(classes) != set(FAILURE_CLASSES):
        raise RuntimeError("Failure class mismatch")

    ARTIFACT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    REPORT_DIR.mkdir(
        parents=True,
        exist_ok=True,
    )

    joblib.dump(
        final_pipeline,
        ARTIFACT_DIR / "selected_pipeline.joblib",
    )

    joblib.dump(
        calibrated_model,
        ARTIFACT_DIR / "calibrated_model.joblib",
    )

    joblib.dump(
        final_pipeline.named_steps["preprocessor"],
        ARTIFACT_DIR / "preprocessor.joblib",
    )

    joblib.dump(
        final_pipeline.named_steps["classifier"],
        ARTIFACT_DIR / "selected_model.joblib",
    )

    # Background data for later SHAP explanations.
    background = X_fit.sample(
        n=min(50, len(X_fit)),
        random_state=RANDOM_STATE,
    )

    background.to_csv(
        ARTIFACT_DIR / "shap_background.csv",
        index=False,
    )

    category_values = {
        column: sorted(
            X_fit[column].dropna().unique().tolist()
        )
        for column in CATEGORICAL_FEATURES
    }

    metadata = {
        "model_version": "2.0.0",
        "feature_version": FEATURE_VERSION,
        "selected_model": best_name,
        "calibration_method": "sigmoid",
        "raw_features": RAW_FEATURES_V2,
        "classes": classes,
        "supported_categories": category_values,
        "python_version": platform.python_version(),
        "sklearn_version": sklearn.__version__,
        "data_origin": "synthetic",
        "real_world_validation": False,
        "automatic_recovery_approved": False,
        "deployment_status": "experimental",
    }

    (
        ARTIFACT_DIR / "model_metadata.json"
    ).write_text(
        json.dumps(metadata, indent=4),
        encoding="utf-8",
    )

    report = {
        "model_version": "2.0.0",
        "selected_model": best_name,
        "validation_comparison": results,
        "test_uncalibrated": raw_metrics,
        "test_calibrated": calibrated_metrics,
        "classification_report": classification_report(
            y_test,
            predictions,
            labels=classes,
            output_dict=True,
            zero_division=0,
        ),
        "confusion_matrix": confusion_matrix(
            y_test,
            predictions,
            labels=classes,
        ).tolist(),
        "class_order": classes,
        "real_world_validation": False,
        "automatic_recovery_approved": False,
    }

    (
        REPORT_DIR / "model_v2_training_report.json"
    ).write_text(
        json.dumps(report, indent=4),
        encoding="utf-8",
    )

    print("\n" + "=" * 70)
    print("MODEL V2 TRAINING SUMMARY")
    print("=" * 70)

    print("Selected model:", best_name)

    for name, value in calibrated_metrics.items():
        print(f"{name:25s}: {value:.4f}")

    print("\nUncalibrated log loss:",
          raw_metrics["log_loss"])

    print("Calibrated log loss:",
          calibrated_metrics["log_loss"])

    print("Model artifacts:", ARTIFACT_DIR)

    print("Automatic recovery: NOT APPROVED")
    print("Real-world validation: NOT COMPLETED")
    print("Training status: PASSED")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
