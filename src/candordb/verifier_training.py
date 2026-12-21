import argparse
import json
import random
from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.calibration import CalibratedClassifierCV
from sklearn.frozen import FrozenEstimator
from sklearn.metrics import brier_score_loss, precision_score

from candordb.verifier import FEATURE_NAMES, FEATURE_SCHEMA_VERSION, SoftVotingVerifier, artifact_path, build_model, feature_vector, grouped_risk_gate, verifier_metrics


def load_candidate_records(path: Path) -> list[dict[str, Any]]:
    records = []
    with path.open(encoding="utf-8") as source:
        for line_number, line in enumerate(source, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            if not isinstance(record, dict) or record.get("label") not in {0, 1}:
                continue
            required = ("question", "database", "candidate_id", "features", "label")
            if not all(key in record for key in required) or not isinstance(record["features"], dict):
                raise ValueError(f"Invalid candidate record at line {line_number}")
            records.append(record)
    if not records:
        raise ValueError("No labeled candidate records were found")
    return records


def select_question_candidates(records: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [record for record in records if record.get("selected") is True]


def partition_records(records: list[dict[str, Any]], seed: int = 42) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    question_databases: dict[str, set[str]] = {}
    for record in records:
        question = " ".join(record["question"].casefold().split())
        question_databases.setdefault(question, set()).add(record["database"])
    parents = {record["database"]: record["database"] for record in records}

    def find(database: str) -> str:
        while parents[database] != database:
            parents[database] = parents[parents[database]]
            database = parents[database]
        return database

    for databases in question_databases.values():
        values = list(databases)
        for database in values[1:]:
            parents[find(database)] = find(values[0])
    groups = {database: find(database) for database in parents}
    unique = sorted(set(groups.values()))
    if len(unique) < 10:
        raise ValueError("At least ten independent database groups are required for train, calibration, validation, and test partitions")
    random.Random(seed).shuffle(unique)
    test_count = max(1, round(len(unique) * 0.15))
    validation_count = max(1, round(len(unique) * 0.15))
    calibration_count = max(1, round(len(unique) * 0.2))
    test_groups = set(unique[:test_count])
    validation_groups = set(unique[test_count:test_count + validation_count])
    calibration_groups = set(unique[test_count + validation_count:test_count + validation_count + calibration_count])
    train_groups = set(unique[test_count + validation_count + calibration_count:])
    split = lambda allowed: [record for record in records if groups[record["database"]] in allowed]
    return split(train_groups), split(calibration_groups), split(validation_groups), split(test_groups)


def evaluate_probabilities(probabilities: list[float], labels: list[int], threshold: float) -> dict[str, Any]:
    accepted = [probability >= threshold for probability in probabilities]
    accepted_labels = [label for label, include in zip(labels, accepted, strict=True) if include]
    false_count = sum(label == 0 for label in accepted_labels)
    positive_count = sum(labels)
    metrics = verifier_metrics(probabilities, labels)
    return {
        "precision": precision_score(accepted_labels, [1] * len(accepted_labels), zero_division=0) if accepted_labels else 0.0,
        "recall": sum(label == 1 for label in accepted_labels) / positive_count if positive_count else 0.0,
        "false_acceptance_rate": false_count / max(sum(label == 0 for label in labels), 1),
        "accepted": len(accepted_labels),
        "coverage": len(accepted_labels) / len(labels),
        "brier_score": brier_score_loss(labels, probabilities),
        "expected_calibration_error": metrics["expected_calibration_error"],
        "risk_coverage": metrics["risk_coverage"],
    }


def _fit_candidate(family: str, training: list[dict[str, Any]], calibration: list[dict[str, Any]]) -> Any:
    matrix = np.asarray([feature_vector(record["features"]) for record in training], dtype=float)
    labels = [int(record["label"]) for record in training]
    if set(labels) != {0, 1}:
        raise ValueError("Training partition must contain both candidate labels")
    estimator = build_model(family)
    estimator.fit(matrix, labels)
    calibration_matrix = np.asarray([feature_vector(record["features"]) for record in calibration], dtype=float)
    calibration_labels = [int(record["label"]) for record in calibration]
    if set(calibration_labels) != {0, 1}:
        raise ValueError("Calibration partition must contain both candidate labels")
    return CalibratedClassifierCV(estimator=FrozenEstimator(estimator), method="sigmoid").fit(calibration_matrix, calibration_labels)


def train_and_compare(dataset_path: Path, model_path: Path | None = None, report_path: Path | None = None, include_catboost: bool = False, include_feedback: bool = False) -> dict[str, Any]:
    model_path = model_path or artifact_path()
    report_path = report_path or model_path.with_name("verifier-report.json")
    candidates = load_candidate_records(dataset_path)
    if include_feedback:
        from candordb.history import candidate_feedback_records

        candidates.extend(candidate_feedback_records())
    selected = select_question_candidates(candidates)
    training, calibration, validation, test = partition_records(selected)
    families = ["logistic_regression", "random_forest"]
    if include_catboost:
        families.append("catboost")
    fitted = {}
    rows = {}
    calibration_scores = {}
    validation_scores = {}
    for family in families:
        model = _fit_candidate(family, training, calibration)
        calibration_matrix = np.asarray([feature_vector(record["features"]) for record in calibration], dtype=float)
        calibration_scores[family] = model.predict_proba(calibration_matrix)[:, 1].tolist()
        validation_matrix = np.asarray([feature_vector(record["features"]) for record in validation], dtype=float)
        validation_scores[family] = model.predict_proba(validation_matrix)[:, 1].tolist()
        test_matrix = np.asarray([feature_vector(record["features"]) for record in test], dtype=float)
        test_scores = model.predict_proba(test_matrix)[:, 1].tolist()
        gate = grouped_risk_gate(
            calibration_scores[family],
            [int(record["label"]) for record in calibration],
            [record["database"] for record in calibration],
        )
        rows[family] = {
            "gate": gate.__dict__,
            "validation": evaluate_probabilities(validation_scores[family], [int(record["label"]) for record in validation], gate.threshold),
            "test": evaluate_probabilities(test_scores, [int(record["label"]) for record in test], gate.threshold),
        }
        fitted[family] = model
    if "catboost" in families:
        ensemble = SoftVotingVerifier((fitted["logistic_regression"], fitted["catboost"]))
        calibration_matrix = np.asarray([feature_vector(record["features"]) for record in calibration], dtype=float)
        validation_matrix = np.asarray([feature_vector(record["features"]) for record in validation], dtype=float)
        test_matrix = np.asarray([feature_vector(record["features"]) for record in test], dtype=float)
        ensemble_calibration_scores = ensemble.predict_proba(calibration_matrix)[:, 1].tolist()
        ensemble_validation_scores = ensemble.predict_proba(validation_matrix)[:, 1].tolist()
        ensemble_gate = grouped_risk_gate(
            ensemble_calibration_scores,
            [int(record["label"]) for record in calibration],
            [record["database"] for record in calibration],
        )
        ensemble_validation = evaluate_probabilities(ensemble_validation_scores, [int(record["label"]) for record in validation], ensemble_gate.threshold)
        best_single_brier = min(rows[family]["validation"]["brier_score"] for family in ("logistic_regression", "catboost"))
        best_single_precision = max(rows[family]["validation"]["precision"] for family in ("logistic_regression", "catboost"))
        if ensemble_validation["brier_score"] <= best_single_brier - 0.01 and ensemble_validation["precision"] >= best_single_precision:
            ensemble_test_scores = ensemble.predict_proba(test_matrix)[:, 1].tolist()
            rows["soft_voting_logistic_catboost"] = {
                "gate": ensemble_gate.__dict__,
                "validation": ensemble_validation,
                "test": evaluate_probabilities(ensemble_test_scores, [int(record["label"]) for record in test], ensemble_gate.threshold),
            }
            fitted["soft_voting_logistic_catboost"] = ensemble
            calibration_scores["soft_voting_logistic_catboost"] = ensemble_calibration_scores
    selected_family = min(
        families,
        key=lambda family: brier_score_loss(
            [int(record["label"]) for record in validation],
            validation_scores[family],
        ),
    )
    if "soft_voting_logistic_catboost" in rows:
        ensemble_brier = rows["soft_voting_logistic_catboost"]["validation"]["brier_score"]
        selected_brier = rows[selected_family]["validation"]["brier_score"]
        if ensemble_brier < selected_brier:
            selected_family = "soft_voting_logistic_catboost"
    selected_test_scores = fitted[selected_family].predict_proba(np.asarray([feature_vector(record["features"]) for record in test], dtype=float))[:, 1].tolist()
    selected_calibration_gate = grouped_risk_gate(
        calibration_scores[selected_family],
        [int(record["label"]) for record in calibration],
        [record["database"] for record in calibration],
    )
    artifact = {
        "model": fitted[selected_family],
        "model_family": selected_family,
        "feature_names": FEATURE_NAMES,
        "feature_schema_version": FEATURE_SCHEMA_VERSION,
        "threshold": selected_calibration_gate.threshold,
        "certified": selected_calibration_gate.certified,
        "gate": selected_calibration_gate.__dict__,
        "dataset": str(dataset_path.resolve()),
        "selected_questions": len(selected),
        "partition_sizes": {"training": len(training), "calibration": len(calibration), "validation": len(validation), "test": len(test)},
        "benchmark_labels_only": all(record.get("label_source", "benchmark") == "benchmark" for record in selected),
        "test_metrics": evaluate_probabilities(selected_test_scores, [int(record["label"]) for record in test], selected_calibration_gate.threshold),
    }
    model_path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, model_path)
    summary = {
        "selected_model": selected_family,
        "models": rows,
        "partition_sizes": artifact["partition_sizes"],
        "label_sources": {source: sum(record.get("label_source", "benchmark") == source for record in selected) for source in {record.get("label_source", "benchmark") for record in selected}},
        "artifact": str(model_path.resolve()),
        "ensemble_experiment": "included only when validation Brier score improves by at least 0.01 and validation precision does not decline" if "catboost" in families else "not run; install the verifier extra and pass --catboost",
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--artifact", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--catboost", action="store_true")
    parser.add_argument("--feedback", action="store_true")
    arguments = parser.parse_args()
    print(json.dumps(train_and_compare(arguments.dataset, arguments.artifact, arguments.report, arguments.catboost, arguments.feedback), indent=2))


if __name__ == "__main__":
    main()
