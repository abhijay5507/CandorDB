from dataclasses import dataclass
from math import log, sqrt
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


def certify_threshold(probabilities: list[float], labels: list[int], threshold: float | None = None, target_error: float = 0.10, confidence: float = 0.95) -> VerificationGate:
    if len(probabilities) != len(labels) or any(label not in {0, 1} for label in labels):
        raise ValueError("Probabilities and binary labels must have the same length")
    if not 0 < target_error <= 1 or not 0 < confidence < 1:
        raise ValueError("Target error and confidence are outside their valid ranges")
    if any(not 0 <= probability <= 1 for probability in probabilities):
        raise ValueError("Probabilities must be between zero and one")
    if not probabilities:
        return VerificationGate(threshold if threshold is not None else 1.0, False, 0, 0, 1.0, target_error, confidence)
    thresholds = [threshold] if threshold is not None else sorted(set(float(score) for score in probabilities))
    adjustment = log(len(thresholds) / (1 - confidence))
    certified_options = []
    for candidate_threshold in thresholds:
        accepted = [label for probability, label in zip(probabilities, labels, strict=True) if probability >= candidate_threshold]
        if not accepted:
            continue
        errors = sum(label == 0 for label in accepted)
        upper = min(1.0, errors / len(accepted) + sqrt(adjustment / (2 * len(accepted))))
        if upper <= target_error:
            certified_options.append((len(accepted), candidate_threshold, errors, upper))
    if not certified_options:
        selected_threshold = threshold if threshold is not None else max(probabilities)
        accepted = [label for probability, label in zip(probabilities, labels, strict=True) if probability >= selected_threshold]
        errors = sum(label == 0 for label in accepted)
        upper = min(1.0, errors / len(accepted) + sqrt(adjustment / (2 * len(accepted)))) if accepted else 1.0
        return VerificationGate(float(selected_threshold), False, len(accepted), errors, upper, target_error, confidence)
    accepted_count, selected_threshold, errors, upper = max(certified_options, key=lambda option: (option[0], -option[1]))
    return VerificationGate(float(selected_threshold), True, accepted_count, errors, upper, target_error, confidence)
