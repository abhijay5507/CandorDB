import json

from sqlalchemy import create_engine

from candordb import evaluation


def create_dataset(tmp_path, gold_sql: str, rows: str) -> tuple:
    database_path = tmp_path / "shop.sqlite"
    engine = create_engine(f"sqlite+pysqlite:///{database_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE products (product_name TEXT, revenue INTEGER)")
        connection.exec_driver_sql(f"INSERT INTO products VALUES {rows}")
    engine.dispose()
    dataset_path = tmp_path / "questions.jsonl"
    dataset_path.write_text(
        json.dumps({"question": "Which product has the highest sales?", "database": "shop.sqlite", "gold_sql": gold_sql}) + "\n",
        encoding="utf-8",
    )
    return dataset_path


def test_candidate_evaluation_labels_ordered_results_and_maps_features(tmp_path, monkeypatch) -> None:
    dataset_path = create_dataset(
        tmp_path,
        "SELECT product_name FROM products ORDER BY revenue DESC",
        "('A', 10), ('B', 20)",
    )
    candidates = [
        "SELECT product_name FROM products ORDER BY revenue DESC",
        "SELECT product_name FROM products WHERE revenue > 0 ORDER BY revenue DESC",
        "SELECT product_name FROM products ORDER BY revenue ASC",
    ]
    monkeypatch.setattr(evaluation, "generate_candidates", lambda *args, **kwargs: candidates)
    output_path = tmp_path / "candidate-results.jsonl"

    summary = evaluation.evaluate_candidate_dataset(dataset_path, output_path)

    rows = [json.loads(line) for line in output_path.read_text(encoding="utf-8").splitlines()]
    assert summary == {"questions": 1, "candidates": 3, "correct_candidates": 2, "candidate_accuracy": 2 / 3}
    assert [row["label"] for row in rows] == [1, 1, 0]
    assert all(row["execution_success"] for row in rows)
    assert all(row["candidate_id"] == row["features"]["candidate_id"] for row in rows)
    assert [row["selected"] for row in rows] == [True, False, False]
    assert all(row["label_source"] == "benchmark" for row in rows)


def test_candidate_evaluation_preserves_duplicates_for_unordered_results(tmp_path, monkeypatch) -> None:
    dataset_path = create_dataset(
        tmp_path,
        "SELECT product_name FROM products",
        "('A', 10), ('A', 10), ('B', 20)",
    )
    candidates = [
        "SELECT product_name FROM products",
        "SELECT product_name FROM products WHERE revenue > 15",
    ]
    monkeypatch.setattr(evaluation, "generate_candidates", lambda *args, **kwargs: candidates)
    output_path = tmp_path / "candidate-results.jsonl"

    summary = evaluation.evaluate_candidate_dataset(dataset_path, output_path)

    rows = [json.loads(line) for line in output_path.read_text(encoding="utf-8").splitlines()]
    assert [row["label"] for row in rows] == [1, 0]
    assert summary["candidates"] == 2


def test_candidate_evaluation_compares_duplicate_column_names_by_position(tmp_path, monkeypatch) -> None:
    dataset_path = create_dataset(
        tmp_path,
        "SELECT product_name AS value, revenue AS value FROM products",
        "('A', 10)",
    )
    monkeypatch.setattr(
        evaluation,
        "generate_candidates",
        lambda *args, **kwargs: ["SELECT product_name AS value, revenue AS value FROM products"],
    )
    output_path = tmp_path / "candidate-results.jsonl"

    summary = evaluation.evaluate_candidate_dataset(dataset_path, output_path)

    row = json.loads(output_path.read_text(encoding="utf-8").strip())
    assert summary["correct_candidates"] == 1
    assert row["label"] == 1


def test_candidate_evaluation_labels_execution_failures_incorrect(tmp_path, monkeypatch) -> None:
    dataset_path = create_dataset(tmp_path, "SELECT product_name FROM products", "('A', 10)")
    monkeypatch.setattr(
        evaluation,
        "generate_candidates",
        lambda *args, **kwargs: ["SELECT missing_column FROM products"],
    )
    output_path = tmp_path / "candidate-results.jsonl"

    summary = evaluation.evaluate_candidate_dataset(dataset_path, output_path)

    row = json.loads(output_path.read_text(encoding="utf-8").strip())
    assert summary["candidates"] == 1
    assert summary["correct_candidates"] == 0
    assert row["execution_success"] is False
    assert row["label"] == 0
    assert row["features"]["execution_success"] == 0.0


def test_candidate_evaluation_normalizes_database_paths_for_splitting(tmp_path, monkeypatch) -> None:
    dataset_path = create_dataset(
        tmp_path,
        "SELECT product_name FROM products",
        "('A', 10)",
    )
    records = [
        {"question": "List products", "database": "shop.sqlite", "gold_sql": "SELECT product_name FROM products"},
        {"question": "Show product names", "database": "./shop.sqlite", "gold_sql": "SELECT product_name FROM products"},
    ]
    dataset_path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    monkeypatch.setattr(
        evaluation,
        "generate_candidates",
        lambda *args, **kwargs: ["SELECT product_name FROM products"],
    )
    output_path = tmp_path / "candidate-results.jsonl"

    evaluation.evaluate_candidate_dataset(dataset_path, output_path)

    rows = [json.loads(line) for line in output_path.read_text(encoding="utf-8").splitlines()]
    assert rows[0]["database"] == rows[1]["database"] == str((tmp_path / "shop.sqlite").resolve())
