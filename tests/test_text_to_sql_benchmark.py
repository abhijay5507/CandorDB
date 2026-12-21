import json
from pathlib import Path

from candordb import evaluation
from candordb import text_to_sql_benchmark as benchmark


BENCHMARK_PATH = Path(__file__).parents[1] / "benchmarks" / "text_to_sql_v1" / "questions.jsonl"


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
    monkeypatch.setattr(benchmark, "_schema_context", lambda *args: "products: name, revenue")
    monkeypatch.setattr(benchmark, "generate_sql", lambda *args, **kwargs: "SELECT name FROM products ORDER BY revenue ASC")
    monkeypatch.setattr(benchmark, "generate_candidates", lambda *args, **kwargs: ["SELECT name FROM products ORDER BY revenue ASC"] * 5)

    report = benchmark.evaluate_text_to_sql_benchmark(dataset_path, tmp_path / "report.json", tmp_path / "details.jsonl")

    assert report["single_query"]["execution_accuracy"] == 0.0
    assert report["multiple_candidate"]["selection_coverage"] == 1.0
    assert report["multiple_candidate"]["selected_winner_accuracy"] == 0.0


def test_latency_metrics_keep_mean_and_median() -> None:
    assert benchmark._latency_summary([1.0, 3.0, 8.0]) == {"mean_ms": 4.0, "median_ms": 3.0}
