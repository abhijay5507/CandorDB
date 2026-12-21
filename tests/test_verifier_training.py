import json

import pytest

from candordb.verifier_training import load_candidate_records, partition_records, select_question_candidates, train_and_compare


def make_records(database_count: int = 40, questions_per_database: int = 10) -> list[dict]:
    records = []
    for database_index in range(database_count):
        for question_index in range(questions_per_database):
            records.append({
                "question": f"question {database_index}-{question_index}",
                "database": f"db-{database_index}",
                "candidate_id": "candidate-1",
                "selected": True,
                "features": {
                    "execution_success": 1.0,
                    "group_agreement": 0.5 + question_index / 20,
                    "duplicate_rate": 0.0,
                    "sql_length": question_index / 100,
                    "join_count": float(question_index % 3),
                    "subquery_count": 0.0,
                    "retrieval_overlap": 0.5,
                },
                "label": question_index % 2,
                "label_source": "benchmark",
            })
    return records


def test_partition_keeps_databases_and_repeated_questions_disjoint() -> None:
    records = make_records()
    records.extend([{**records[0], "database": "db-extra"}, {**records[1], "database": "db-extra"}])

    training, calibration, validation, test = partition_records(records)

    partitions = [training, calibration, validation, test]
    for left_index, left in enumerate(partitions):
        for right in partitions[left_index + 1:]:
            assert {row["database"] for row in left}.isdisjoint({row["database"] for row in right})
            assert {row["question"] for row in left}.isdisjoint({row["question"] for row in right})


def test_training_uses_only_the_marked_winning_candidate() -> None:
    records = [
        {"question": "same", "database": "db-a", "selected": True, "features": {}, "label": 1},
        {"question": "same", "database": "db-a", "selected": False, "features": {}, "label": 0},
        {"question": "same", "database": "db-b", "selected": False, "features": {}, "label": 1},
    ]

    assert select_question_candidates(records) == [records[0]]


def test_training_produces_report_and_uncertified_artifact_when_evidence_is_small(tmp_path) -> None:
    dataset_path = tmp_path / "candidates.jsonl"
    dataset_path.write_text("".join(json.dumps(row) + "\n" for row in make_records()), encoding="utf-8")
    artifact_path = tmp_path / "model.joblib"
    report_path = tmp_path / "report.json"

    summary = train_and_compare(dataset_path, artifact_path, report_path)

    import joblib

    artifact = joblib.load(artifact_path)
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert summary["selected_model"] in {"logistic_regression", "random_forest"}
    assert artifact["certified"] is False
    assert artifact["partition_sizes"]["test"] > 0
    assert report["models"][summary["selected_model"]]["test"]["brier_score"] >= 0


def test_training_rejects_too_few_database_groups(tmp_path) -> None:
    dataset_path = tmp_path / "small.jsonl"
    dataset_path.write_text("".join(json.dumps(row) + "\n" for row in make_records(5)), encoding="utf-8")

    with pytest.raises(ValueError, match="ten independent database groups"):
        train_and_compare(dataset_path, tmp_path / "model.joblib", tmp_path / "report.json")


def test_training_loader_excludes_unlabeled_records(tmp_path) -> None:
    dataset_path = tmp_path / "records.jsonl"
    dataset_path.write_text(json.dumps({"label": None}) + "\n", encoding="utf-8")

    with pytest.raises(ValueError, match="No labeled candidate"):
        load_candidate_records(dataset_path)
