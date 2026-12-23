import json
import sys
from pathlib import Path

import pytest

from candordb import evaluation
from candordb import text_to_sql_benchmark as benchmark


BENCHMARK_PATH = Path(__file__).parents[1] / "benchmarks" / "text_to_sql_v1" / "questions.jsonl"


class DummyGenerator:
    def close(self) -> None:
        pass


def test_synthetic_benchmark_gold_queries_validate_and_execute() -> None:
    records = evaluation.load_dataset(BENCHMARK_PATH)
    database_paths = set()
    categories = set()
    engines = {}
    try:
        assert len(records) >= 50
        for record in records:
            database_path = (BENCHMARK_PATH.parent / record["database"]).resolve()
            database_paths.add(record["database_id"])
            categories.add(record["category"])
            engine = engines.get(database_path)
            if engine is None:
                engine = evaluation.create_read_only_engine(database_path)
                engines[database_path] = engine
            evaluation.execute_sqlite(engine, record["gold_sql"])
        assert len(database_paths) >= 5
        assert {"basic_select", "filtering", "sorting", "count", "sum", "average", "minimum", "maximum", "group_by_having", "join", "subquery", "date_analytics", "distinct", "numeric_comparison", "complex_analytical"} <= categories
    finally:
        for engine in engines.values():
            engine.dispose()


def test_benchmark_metrics_report_candidate_winner_and_abstention(tmp_path, monkeypatch) -> None:
    dataset_path = tmp_path / "questions.jsonl"
    database_path = tmp_path / "shop.sqlite"
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite+pysqlite:///{database_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE products (name TEXT, revenue INTEGER)")
        connection.exec_driver_sql("INSERT INTO products VALUES ('A', 10), ('B', 20)")
    engine.dispose()
    records = [
        {"dataset_version": "test", "question_id": "q1", "database_id": "shop", "database": "shop.sqlite", "category": "sorting", "question": "Order products by revenue", "gold_sql": "SELECT name FROM products ORDER BY revenue DESC"},
        {"dataset_version": "test", "question_id": "q2", "database_id": "shop", "database": "shop.sqlite", "category": "filtering", "question": "Find a missing item", "gold_sql": "SELECT name FROM products WHERE revenue > 100"},
    ]
    dataset_path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    monkeypatch.setattr(benchmark, "get_generator", lambda **kwargs: DummyGenerator())
    monkeypatch.setattr(benchmark, "_schema_context", lambda *args: "products: name, revenue")
    monkeypatch.setattr(benchmark, "generate_sql", lambda question, *args, **kwargs: "SELECT name FROM products ORDER BY revenue DESC" if question.startswith("Order") else "SELECT name FROM products WHERE revenue > 100")

    def generate(question, *args, **kwargs):
        if question.startswith("Order"):
            return [
                "SELECT name FROM products ORDER BY revenue DESC",
                "SELECT name FROM products WHERE revenue > 0 ORDER BY revenue DESC",
                "SELECT name FROM products ORDER BY revenue ASC",
                "SELECT name FROM products ORDER BY revenue DESC",
            ]
        return ["DELETE FROM products", "SELECT missing FROM products"]

    monkeypatch.setattr(benchmark, "generate_candidates", generate)
    report_path = tmp_path / "report.json"
    details_path = tmp_path / "details.jsonl"
    report = benchmark.evaluate_text_to_sql_benchmark(dataset_path, report_path, details_path)
    details = [json.loads(line) for line in details_path.read_text(encoding="utf-8").splitlines()]

    assert report["single_query"]["execution_accuracy"] == 1.0
    assert report["multiple_candidate"]["candidate_count"] == 5
    assert report["multiple_candidate"]["generated_candidate_count"] == 6
    assert report["multiple_candidate"]["duplicate_candidate_count"] == 1
    assert report["multiple_candidate"]["selected_winner_accuracy"] == 1.0
    assert report["multiple_candidate"]["selection_coverage"] == 0.5
    assert report["multiple_candidate"]["abstention_rate"] == 0.5
    assert report["multiple_candidate"]["sql_validation_failure_count"] == 1
    assert report["multiple_candidate"]["sql_execution_failure_count"] == 1
    assert details[0]["winner_correct"] is True
    assert details[1]["winner_candidate_id"] is None
    assert report_path.is_file()


def test_benchmark_winner_can_be_wrong_even_when_candidates_agree(tmp_path, monkeypatch) -> None:
    dataset_path = tmp_path / "questions.jsonl"
    database_path = tmp_path / "shop.sqlite"
    from sqlalchemy import create_engine

    engine = create_engine(f"sqlite+pysqlite:///{database_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE products (name TEXT, revenue INTEGER)")
        connection.exec_driver_sql("INSERT INTO products VALUES ('A', 10), ('B', 20)")
    engine.dispose()
    dataset_path.write_text(json.dumps({"database": "shop.sqlite", "category": "sorting", "question": "Which product is highest?", "gold_sql": "SELECT name FROM products ORDER BY revenue DESC"}) + "\n", encoding="utf-8")
    monkeypatch.setattr(benchmark, "get_generator", lambda **kwargs: DummyGenerator())
    monkeypatch.setattr(benchmark, "_schema_context", lambda *args: "products: name, revenue")
    monkeypatch.setattr(benchmark, "generate_sql", lambda *args, **kwargs: "SELECT name FROM products ORDER BY revenue ASC")
    monkeypatch.setattr(benchmark, "generate_candidates", lambda *args, **kwargs: ["SELECT name FROM products ORDER BY revenue ASC"] * 5)

    report = benchmark.evaluate_text_to_sql_benchmark(dataset_path, tmp_path / "report.json", tmp_path / "details.jsonl")

    assert report["single_query"]["execution_accuracy"] == 0.0
    assert report["multiple_candidate"]["selection_coverage"] == 1.0
    assert report["multiple_candidate"]["selected_winner_accuracy"] == 0.0


def test_latency_metrics_keep_mean_and_median() -> None:
    assert benchmark._latency_summary([1.0, 3.0, 8.0]) == {"mean_ms": 4.0, "median_ms": 3.0}


def _checkpoint_row(question_id: str, category: str = "basic_select") -> dict:
    return {
        "question_id": question_id,
        "database_id": "shop",
        "question": question_id,
        "category": category,
        "database": "shop.sqlite",
        "single_correct": True,
        "single_generation_error": None,
        "candidate_attempts": [],
        "candidate_generation_returned_count": 0,
        "winner_candidate_id": None,
        "winner_correct": None,
        "tie": False,
        "candidate_generation_error": None,
        "latency_ms": {},
    }


def test_benchmark_limit_progress_interrupt_resume_and_duplicate_prevention(tmp_path, monkeypatch, capsys) -> None:
    dataset_path = tmp_path / "questions.jsonl"
    database_path = tmp_path / "shop.sqlite"
    database_path.touch()
    records = [
        {"question_id": f"q-{index}", "database": "shop.sqlite", "category": "basic_select", "question": f"Question {index}", "gold_sql": "SELECT 1"}
        for index in range(1, 4)
    ]
    dataset_path.write_text("".join(json.dumps(record) + "\n" for record in records), encoding="utf-8")
    report_path = tmp_path / "report.json"
    details_path = tmp_path / "details.jsonl"
    calls = []

    def interrupted_question(record, *args):
        calls.append(record["question_id"])
        if record["question_id"] == "q-2":
            raise KeyboardInterrupt
        return _checkpoint_row(record["question_id"])

    monkeypatch.setattr(benchmark, "_question_result", interrupted_question)
    report = benchmark.evaluate_text_to_sql_benchmark(
        dataset_path, report_path, details_path, "test-model", "test-provider", 5, limit=2, progress=True
    )

    assert report["status"] == "interrupted"
    assert report["completed_question_count"] == 1
    assert report["dataset_question_count"] == 3
    assert calls == ["q-1", "q-2"]
    assert "[1/2] basic_select - q-1 - Results saved" in capsys.readouterr().out
    saved_row = details_path.read_text(encoding="utf-8")
    details_path.write_text(saved_row + saved_row, encoding="utf-8")
    calls.clear()
    monkeypatch.setattr(
        benchmark,
        "_question_result",
        lambda record, *args: calls.append(record["question_id"]) or _checkpoint_row(record["question_id"]),
    )

    resumed = benchmark.evaluate_text_to_sql_benchmark(
        dataset_path, report_path, details_path, "test-model", "test-provider", 5, resume=True
    )
    saved_rows = [json.loads(line) for line in details_path.read_text(encoding="utf-8").splitlines()]

    assert resumed["status"] == "completed"
    assert resumed["completed_question_count"] == 3
    assert calls == ["q-2", "q-3"]
    assert [row["question_id"] for row in saved_rows] == ["q-1", "q-2", "q-3"]


def test_benchmark_resume_rejects_changed_run_configuration(tmp_path, monkeypatch) -> None:
    dataset_path = tmp_path / "questions.jsonl"
    (tmp_path / "shop.sqlite").touch()
    dataset_path.write_text(
        json.dumps({"question_id": "q-1", "database": "shop.sqlite", "question": "List", "gold_sql": "SELECT 1"}) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(benchmark, "_question_result", lambda record, *args: _checkpoint_row(record["question_id"]))
    report_path = tmp_path / "report.json"
    details_path = tmp_path / "details.jsonl"
    benchmark.evaluate_text_to_sql_benchmark(dataset_path, report_path, details_path, "test-model", "test-provider", 5)

    with pytest.raises(ValueError, match="do not match"):
        benchmark.evaluate_text_to_sql_benchmark(
            dataset_path, report_path, details_path, "test-model", "test-provider", 4, resume=True
        )


def test_benchmark_cli_loads_configuration_and_passes_limit(tmp_path, monkeypatch) -> None:
    dataset_path = tmp_path / "questions.jsonl"
    dataset_path.touch()
    configuration_calls = []
    evaluation_calls = []
    monkeypatch.setattr(sys, "argv", ["candordb-benchmark", str(dataset_path), "--limit", "3", "--resume"])
    monkeypatch.setattr(benchmark, "load_configuration", lambda: configuration_calls.append(True))
    monkeypatch.setattr(
        benchmark,
        "evaluate_text_to_sql_benchmark",
        lambda *args, **kwargs: evaluation_calls.append((args, kwargs)) or {"status": "completed"},
    )

    benchmark.main()

    assert configuration_calls == [True]
    assert evaluation_calls[0][0][0] == dataset_path.resolve()
    assert evaluation_calls[0][0][6:8] == (True, 3)
    assert evaluation_calls[0][1]["progress"] is True
