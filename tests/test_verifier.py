import pytest

from candordb.verifier import certify_threshold, leakage_group_ids, split_by_database, train_calibrated_verifier, verifier_metrics


def test_split_keeps_databases_disjoint() -> None:
    records = [{"database": f"db-{index}", "question": f"question {index}"} for index in range(20)]

    train, test = split_by_database(records)

    assert {records[index]["database"] for index in train}.isdisjoint({records[index]["database"] for index in test})
    assert {records[index]["question"] for index in train}.isdisjoint({records[index]["question"] for index in test})


def test_split_keeps_repeated_questions_in_same_partition() -> None:
    records = [{"database": "db-a", "question": "same"}, {"database": "db-b", "question": "same"}, {"database": "db-c", "question": "different"}, {"database": "db-d", "question": "another"}]

    train, test = split_by_database(records)

    assert {records[index]["question"] for index in train}.isdisjoint({records[index]["question"] for index in test})


def test_leakage_groups_connect_normalized_repeated_questions_transitively() -> None:
    records = [
        {"database": "db-a", "question": "Which products sold?"},
        {"database": "db-b", "question": "  WHICH PRODUCTS   SOLD? "},
        {"database": "db-b", "question": "Count orders"},
        {"database": "db-c", "question": "count   orders"},
    ]

    with pytest.raises(ValueError, match="overlap prevents"):
        leakage_group_ids(records)


def test_training_uses_separate_database_question_groups() -> None:
    pytest.importorskip("sklearn")
    records = [{"database": f"db-{database}", "question": f"question-{database}-{question}"} for database in range(8) for question in range(8)]
    groups = leakage_group_ids(records)
    features = [{"execution_success": float(question % 2), "group_agreement": 0.5, "duplicate_rate": 0.0} for database in range(8) for question in range(8)]
    labels = [question % 2 for database in range(8) for question in range(8)]

    model, training_indexes, calibration_indexes = train_calibrated_verifier(features, labels, groups)

    assert set(groups[index] for index in training_indexes).isdisjoint(set(groups[index] for index in calibration_indexes))
    predicted = model.predict_proba([[1.0, 0.5, 0.0, 0.0, 0.0, 0.0, 0.0]])
    assert predicted.shape == (1, 2)
    assert 0 <= predicted[0][1] <= 1


def test_split_rejects_single_database() -> None:
    with pytest.raises(ValueError, match="distinct databases"):
        split_by_database([{"database": "same"}] * 10)


def test_gate_does_not_certify_empty_or_underpowered_calibration() -> None:
    empty = certify_threshold([], [])
    few = certify_threshold([0.95] * 5, [1] * 5)

    assert empty.certified is False
    assert few.certified is False


def test_row_level_gate_never_claims_database_independent_certification() -> None:
    gate = certify_threshold([0.95] * 200, [1] * 200)

    assert gate.certified is False
    assert gate.upper_error_bound == 1.0


def test_gate_selects_only_thresholds_with_simultaneous_risk_bound() -> None:
    probabilities = [0.9] * 200 + [0.4] * 300
    labels = [1] * 200 + [0] * 300

    gate = certify_threshold(probabilities, labels, database_groups=[f"db-{index}" for index in range(len(labels))])

    assert gate.certified is True
    assert gate.threshold == 0.9
    assert gate.accepted == 200


def test_metrics_report_calibration_and_risk_coverage() -> None:
    metrics = verifier_metrics([0.9, 0.6, 0.2], [1, 0, 0])

    assert metrics["brier_score"] > 0
    assert metrics["expected_calibration_error"] > 0
    assert metrics["risk_coverage"][0]["coverage"] == 1 / 3
