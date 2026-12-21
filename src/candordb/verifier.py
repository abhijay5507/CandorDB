from dataclasses import dataclass
from math import log, sqrt
import os
from pathlib import Path
import random
from typing import Any

FEATURE_NAMES = (
    "execution_success",
    "group_agreement",
    "duplicate_rate",
    "sql_length",
    "join_count",
    "subquery_count",
    "retrieval_overlap",
)
FEATURE_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class SoftVotingVerifier:
    models: tuple[Any, Any]

    def predict_proba(self, features: Any) -> Any:
        import numpy as np

        probabilities = [model.predict_proba(features)[:, 1] for model in self.models]
        positive = np.mean(probabilities, axis=0)
        return np.column_stack((1 - positive, positive))


def artifact_path() -> Path:
    configured = os.getenv("CANDORDB_VERIFIER_PATH")
    if configured:
        return Path(configured).expanduser()
    root = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local")) / "CandorDB"
    return root / "verifier.joblib"


def load_artifact() -> dict[str, Any] | None:
    path = artifact_path()
    if not path.is_file():
        return None
    try:
        import joblib

        artifact = joblib.load(path)
    except Exception:
        return None
    if not isinstance(artifact, dict) or artifact.get("feature_schema_version") != FEATURE_SCHEMA_VERSION:
        return None
    if tuple(artifact.get("feature_names", ())) != FEATURE_NAMES:
        return None
    if "model" not in artifact or not isinstance(artifact.get("threshold"), (int, float)):
        return None
    return artifact


@dataclass(frozen=True)
class VerificationGate:
    threshold: float
    certified: bool
    accepted: int
    errors: int
    upper_error_bound: float
    target_error: float = 0.10
    confidence: float = 0.95


def verifier_metrics(probabilities: list[float], labels: list[int], bins: int = 10) -> dict[str, Any]:
    if len(probabilities) != len(labels) or not labels:
        raise ValueError("Probabilities and labels must have the same nonzero length")
    if any(not 0 <= probability <= 1 for probability in probabilities) or any(label not in {0, 1} for label in labels):
        raise ValueError("Probabilities must be between zero and one and labels must be binary")
    pairs = sorted(zip(probabilities, labels, strict=True), reverse=True)
    risk_coverage = []
    errors = 0
    for index, (probability, label) in enumerate(pairs, start=1):
        errors += int(label == 0)
        risk_coverage.append({"coverage": index / len(pairs), "risk": errors / index, "threshold": float(probability)})
    brier = sum((probability - label) ** 2 for probability, label in zip(probabilities, labels, strict=True)) / len(labels)
    calibration_error = 0.0
    for bin_index in range(bins):
        lower = bin_index / bins
        upper = (bin_index + 1) / bins
        selected = [(probability, label) for probability, label in zip(probabilities, labels, strict=True) if lower <= probability < upper or bin_index == bins - 1 and probability == 1]
        if selected:
            confidence = sum(probability for probability, _ in selected) / len(selected)
            accuracy = sum(label for _, label in selected) / len(selected)
            calibration_error += len(selected) / len(labels) * abs(confidence - accuracy)
    return {"brier_score": brier, "expected_calibration_error": calibration_error, "risk_coverage": risk_coverage}


def leakage_group_ids(records: list[dict[str, Any]]) -> list[str]:
    groups = [str(record["database"]) for record in records]
    if len(set(groups)) < 2:
        raise ValueError("At least two distinct databases are required for a leakage-safe split")
    parents = {group: group for group in groups}

    def find(group: str) -> str:
        while parents[group] != group:
            parents[group] = parents[parents[group]]
            group = parents[group]
        return group

    def union(first: str, second: str) -> None:
        first_root = find(first)
        second_root = find(second)
        if first_root != second_root:
            parents[second_root] = first_root

    seen_questions: dict[str, str] = {}
    for record in records:
        question = " ".join(str(record.get("question", "")).casefold().split())
        database = str(record["database"])
        if question in seen_questions:
            union(database, seen_questions[question])
        else:
            seen_questions[question] = database
    groups = [find(group) for group in groups]
    unique_groups = sorted(set(groups))
    if len(unique_groups) < 2:
        raise ValueError("Question and database overlap prevents a leakage-safe split")
    return groups


def split_by_database(records: list[dict[str, Any]], test_fraction: float = 0.2, seed: int = 42) -> tuple[list[int], list[int]]:
    groups = leakage_group_ids(records)
    unique_groups = sorted(set(groups))
    random.Random(seed).shuffle(unique_groups)
    test_count = max(1, min(len(unique_groups) - 1, round(len(unique_groups) * test_fraction)))
    test_groups = set(unique_groups[:test_count])
    train = [index for index, group in enumerate(groups) if group not in test_groups]
    test = [index for index, group in enumerate(groups) if group in test_groups]
    return train, test


def train_calibrated_verifier(features: list[dict[str, float]], labels: list[int], leakage_groups: list[str], calibration_fraction: float = 0.25) -> tuple[Any, list[int], list[int]]:
    import numpy as np
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.frozen import FrozenEstimator
    from sklearn.linear_model import LogisticRegression
    from sklearn.model_selection import GroupShuffleSplit

    if len(features) != len(labels) or len(features) != len(leakage_groups) or len(features) < 20:
        raise ValueError("At least 20 labeled feature rows are required")
    if set(labels) != {0, 1}:
        raise ValueError("Training labels must contain both correct and incorrect examples")
    matrix = np.array([[float(row.get(name, 0.0)) for name in FEATURE_NAMES] for row in features])
    splitter = GroupShuffleSplit(n_splits=1, test_size=calibration_fraction, random_state=42)
    fit_indexes, calibration_indexes = next(splitter.split(matrix, labels, groups=leakage_groups))
    fit_labels = np.array(labels)[fit_indexes]
    calibration_labels = np.array(labels)[calibration_indexes]
    if set(fit_labels) != {0, 1} or set(calibration_labels) != {0, 1}:
        raise ValueError("Training and calibration partitions must each contain both labels")
    base = LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42)
    base.fit(matrix[fit_indexes], fit_labels)
    model = CalibratedClassifierCV(estimator=FrozenEstimator(base), method="sigmoid")
    model.fit(matrix[calibration_indexes], calibration_labels)
    return model, fit_indexes.tolist(), calibration_indexes.tolist()


def feature_vector(features: dict[str, Any]) -> list[float]:
    return [float(features.get(name, 0.0)) for name in FEATURE_NAMES]


def build_model(family: str, seed: int = 42) -> Any:
    from sklearn.ensemble import RandomForestClassifier
    from sklearn.linear_model import LogisticRegression

    if family == "logistic_regression":
        return LogisticRegression(max_iter=1000, class_weight="balanced", random_state=seed)
    if family == "random_forest":
        return RandomForestClassifier(n_estimators=200, min_samples_leaf=3, class_weight="balanced_subsample", random_state=seed, n_jobs=-1)
    if family == "catboost":
        try:
            from catboost import CatBoostClassifier
        except ImportError as exc:
            raise RuntimeError("Install CandorDB with the verifier extra to compare CatBoost") from exc
        return CatBoostClassifier(iterations=300, depth=5, learning_rate=0.04, loss_function="Logloss", verbose=False, random_seed=seed, allow_writing_files=False, thread_count=4)
    raise ValueError(f"Unknown verifier model family: {family}")


def grouped_risk_gate(probabilities: list[float], labels: list[int], databases: list[str], target_error: float = 0.10, confidence: float = 0.95, fixed_threshold: float | None = None) -> VerificationGate:
    if not (len(probabilities) == len(labels) == len(databases)) or not probabilities:
        raise ValueError("Probabilities, labels, and database groups must have equal nonzero lengths")
    if any(not 0 <= probability <= 1 for probability in probabilities) or any(label not in {0, 1} for label in labels):
        raise ValueError("Probabilities must be between zero and one and labels must be binary")
    if not 0 < target_error <= 1 or not 0 < confidence < 1:
        raise ValueError("Target error and confidence are outside their valid ranges")
    thresholds = [fixed_threshold] if fixed_threshold is not None else sorted(set(probabilities))
    adjustment = log(len(thresholds) / (1 - confidence))
    options = []
    for threshold in thresholds:
        grouped: dict[str, list[int]] = {}
        for probability, label, database in zip(probabilities, labels, databases, strict=True):
            if probability >= threshold:
                grouped.setdefault(database, []).append(label)
        if len(grouped) < 20:
            continue
        group_risks = [sum(label == 0 for label in group) / len(group) for group in grouped.values()]
        risk = sum(group_risks) / len(group_risks)
        upper = min(1.0, risk + sqrt(adjustment / (2 * len(group_risks))))
        accepted = sum(len(group) for group in grouped.values())
        errors = sum(label == 0 for group in grouped.values() for label in group)
        if upper <= target_error:
            options.append((accepted, threshold, errors, upper))
    if not options:
        return VerificationGate(max(thresholds), False, 0, 0, 1.0, target_error, confidence)
    accepted, threshold, errors, upper = max(options, key=lambda item: (item[0], -item[1]))
    return VerificationGate(float(threshold), True, accepted, errors, upper, target_error, confidence)


def certify_threshold(probabilities: list[float], labels: list[int], threshold: float | None = None, target_error: float = 0.10, confidence: float = 0.95, database_groups: list[str] | None = None) -> VerificationGate:
    if database_groups is not None:
        return grouped_risk_gate(probabilities, labels, database_groups, target_error, confidence, threshold)
    if len(probabilities) != len(labels) or any(label not in {0, 1} for label in labels):
        raise ValueError("Probabilities and binary labels must have the same length")
    if not 0 < target_error <= 1 or not 0 < confidence < 1:
        raise ValueError("Target error and confidence are outside their valid ranges")
    if any(not 0 <= probability <= 1 for probability in probabilities):
        raise ValueError("Probabilities must be between zero and one")
    selected_threshold = threshold if threshold is not None else max(probabilities, default=1.0)
    return VerificationGate(float(selected_threshold), False, 0, 0, 1.0, target_error, confidence)
