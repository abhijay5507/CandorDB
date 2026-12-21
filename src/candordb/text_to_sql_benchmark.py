import argparse
import json
import os
import statistics
import time
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import inspect
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlglot import exp, parse_one

from candordb import evaluation
from candordb.ensemble import run_candidates
from candordb.generation import GenerationError, generate_candidates, generate_sql
from candordb.retrieval import retrieve_schema_context


def _schema_context(engine: Engine, question: str) -> str:
    inspector = inspect(engine)
    tables = {
        table: [(column["name"], str(column["type"])) for column in inspector.get_columns(table)]
        for table in inspector.get_table_names()
    }
    relationships = []
    for table in tables:
        for foreign_key in inspector.get_foreign_keys(table):
            target = foreign_key.get("referred_table")
            if target in tables:
                relationships.append((table, target))
    try:
        return retrieve_schema_context(question, tables, relationships)
    except ValueError:
        return evaluation.get_sqlite_schema(engine)


def _milliseconds(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 3)


def _latency_summary(values: list[float]) -> dict[str, float]:
    if not values:
        return {"mean_ms": 0.0, "median_ms": 0.0}
    return {"mean_ms": round(statistics.mean(values), 3), "median_ms": round(statistics.median(values), 3)}


def _safe_error(error: Exception) -> str:
    return type(error).__name__


def _resolve_database(dataset_path: Path, record: dict[str, Any]) -> Path:
    database_path = Path(record["database"])
    if not database_path.is_absolute():
        database_path = dataset_path.parent / database_path
    return database_path.resolve()


def _question_result(record: dict[str, Any], database_path: Path, engine: Engine, model: str | None, provider: str | None, candidate_count: int) -> dict[str, Any]:
    total_start = time.perf_counter()
    schema = _schema_context(engine, record["question"])
    gold_ordered = bool(parse_one(record["gold_sql"], read="sqlite").find(exp.Order))
    gold_result = evaluation.execute_sqlite(engine, record["gold_sql"], preserve_order=gold_ordered)
    result: dict[str, Any] = {
        "question_id": record.get("question_id"),
        "database_id": record.get("database_id", database_path.stem),
        "question": record["question"],
        "category": record.get("category", "uncategorized"),
        "database": str(database_path),
        "single_sql": None,
        "single_correct": False,
        "single_error": None,
        "single_generation_error": None,
        "candidate_attempts": [],
        "candidate_generation_returned_count": 0,
        "winner_candidate_id": None,
        "winner_correct": None,
        "tie": False,
        "candidate_generation_error": None,
        "latency_ms": {},
    }
    single_generation_start = time.perf_counter()
    try:
        result["single_sql"] = generate_sql(record["question"], schema, "sqlite", model=model, provider=provider)
    except (GenerationError, ValueError, SQLAlchemyError) as error:
        result["single_error"] = _safe_error(error)
        result["single_generation_error"] = _safe_error(error)
    result["latency_ms"]["single_generation"] = _milliseconds(single_generation_start)
    if result["single_sql"] is not None:
        single_execution_start = time.perf_counter()
        try:
            predicted = evaluation.execute_sqlite(engine, result["single_sql"], preserve_order=gold_ordered)
            result["single_correct"] = predicted == gold_result
        except (ValueError, SQLAlchemyError) as error:
            result["single_error"] = _safe_error(error)
        result["latency_ms"]["single_validation_execution"] = _milliseconds(single_execution_start)
    else:
        result["latency_ms"]["single_validation_execution"] = 0.0

    candidate_generation_start = time.perf_counter()
    sql_candidates = []
    try:
        sql_candidates = generate_candidates(
            record["question"], schema, "sqlite", count=candidate_count, model=model, provider=provider
        )
    except (GenerationError, ValueError, SQLAlchemyError) as error:
        result["candidate_generation_error"] = _safe_error(error)
    result["latency_ms"]["candidate_generation"] = _milliseconds(candidate_generation_start)
    result["candidate_generation_returned_count"] = len(sql_candidates)
    if sql_candidates:
        candidate_evaluation_start = time.perf_counter()
        outcome = run_candidates(
            sql_candidates,
            lambda sql: evaluation._candidate_rows(engine, sql),
            "sqlite",
            retrieval_context=schema,
        )
        feature_by_id = {feature["candidate_id"]: feature for feature in outcome["features"]}
        winner = outcome["winner"]
        result["winner_candidate_id"] = winner["candidate_id"] if winner else None
        result["tie"] = outcome["tie"]
        for attempt in outcome["attempts"]:
            candidate_result = attempt.get("result") or {}
            correct = attempt["success"] and evaluation._candidate_result(candidate_result.get("values", []), gold_ordered) == gold_result
            result["candidate_attempts"].append({
                "candidate_id": attempt["candidate_id"],
                "sql": attempt["sql"],
                "success": attempt["success"],
                "stage": attempt["stage"],
                "error": attempt["error"],
                "result_group": attempt["group"],
                "group_size": attempt["group_size"],
                "correct": bool(correct),
                "selected": attempt["candidate_id"] == result["winner_candidate_id"],
                "features": feature_by_id[attempt["candidate_id"]],
            })
        winner_attempt = next((attempt for attempt in result["candidate_attempts"] if attempt["selected"]), None)
        result["winner_correct"] = winner_attempt["correct"] if winner_attempt else None
        result["latency_ms"]["candidate_validation_execution_voting"] = _milliseconds(candidate_evaluation_start)
    else:
        result["latency_ms"]["candidate_validation_execution_voting"] = 0.0
    result["latency_ms"]["total"] = _milliseconds(total_start)
    return result


def _rate(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _metrics(rows: list[dict[str, Any]]) -> dict[str, Any]:
    question_count = len(rows)
    attempts = [attempt for row in rows for attempt in row["candidate_attempts"]]
    selected = [row for row in rows if row["winner_candidate_id"] is not None]
    candidate_correct = sum(attempt["correct"] for attempt in attempts)
    winner_correct = sum(bool(row["winner_correct"]) for row in selected)
    validation_failures = sum(attempt["stage"] == "validation" for attempt in attempts)
    execution_failures = sum(attempt["stage"] == "execution" for attempt in attempts)
    candidate_generation_failures = sum(row["candidate_generation_error"] is not None for row in rows)
    latency_fields = ("single_generation", "single_validation_execution", "candidate_generation", "candidate_validation_execution_voting", "total")
    latency = {
        name: _latency_summary([row["latency_ms"].get(name, 0.0) for row in rows])
        for name in latency_fields
    }
    return {
        "questions": question_count,
        "single_query_correct": sum(row["single_correct"] for row in rows),
        "single_query_execution_accuracy": _rate(sum(row["single_correct"] for row in rows), question_count),
        "candidate_count": len(attempts),
        "generated_candidate_count": sum(row["candidate_generation_returned_count"] for row in rows),
        "duplicate_candidate_count": sum(row["candidate_generation_returned_count"] for row in rows) - len(attempts),
        "candidate_correct": candidate_correct,
        "candidate_accuracy": _rate(candidate_correct, len(attempts)),
        "selected_winners": len(selected),
        "selected_winner_correct": winner_correct,
        "selected_winner_accuracy": _rate(winner_correct, len(selected)),
        "selected_winner_accuracy_over_all_questions": _rate(winner_correct, question_count),
        "selection_coverage": _rate(len(selected), question_count),
        "abstention_count": question_count - len(selected),
        "abstention_rate": _rate(question_count - len(selected), question_count),
        "tie_count": sum(row["tie"] for row in rows),
        "single_generation_failure_count": sum(row["single_generation_error"] is not None for row in rows),
        "single_generation_failure_rate": _rate(sum(row["single_generation_error"] is not None for row in rows), question_count),
        "candidate_generation_failure_count": candidate_generation_failures,
        "generation_failure_rate": _rate(candidate_generation_failures, question_count),
        "sql_validation_failure_count": validation_failures,
        "sql_validation_failure_rate": _rate(validation_failures, len(attempts)),
        "sql_execution_failure_count": execution_failures,
        "sql_execution_failure_rate": _rate(execution_failures, len(attempts)),
        "latency": latency,
    }


def evaluate_text_to_sql_benchmark(
    dataset_path: Path,
    report_path: Path,
    details_path: Path,
    model: str | None = None,
    provider: str | None = None,
    candidate_count: int = 5,
) -> dict[str, Any]:
    if candidate_count < 1:
        raise ValueError("candidate_count must be at least one")
    records = evaluation.load_dataset(dataset_path)
    databases = {_resolve_database(dataset_path, record) for record in records}
    engines: dict[Path, Engine] = {}
    results = []
    try:
        for database_path in sorted(databases):
            engines[database_path] = evaluation.create_read_only_engine(database_path)
        for record in records:
            database_path = _resolve_database(dataset_path, record)
            results.append(_question_result(record, database_path, engines[database_path], model, provider, candidate_count))
    finally:
        for engine in engines.values():
            engine.dispose()

    categories: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in results:
        categories[row["category"]].append(row)
    selected_provider = provider or os.getenv("AI_PROVIDER", "gemini")
    selected_model = model or os.getenv("GEMINI_MODEL", "gemini-3.8-flash")
    report = {
        "dataset_version": records[0].get("dataset_version", "unspecified") if records else "unspecified",
        "dataset": str(dataset_path.resolve()),
        "evaluation_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "question_count": len(records),
        "database_schema_count": len(databases),
        "provider": selected_provider,
        "model": selected_model if selected_provider.casefold() == "gemini" else model,
        "candidate_count_requested": candidate_count,
        "retrieval_mode": os.getenv("CANDORDB_RETRIEVAL_MODE", "lexical"),
        "single_query": {
            "execution_accuracy": _metrics(results)["single_query_execution_accuracy"],
            "correct": _metrics(results)["single_query_correct"],
            "questions": len(results),
        },
        "multiple_candidate": {
            key: value
            for key, value in _metrics(results).items()
            if key not in {"single_query_correct", "single_query_execution_accuracy", "questions"}
        },
        "per_category": {category: _metrics(category_rows) for category, category_rows in sorted(categories.items())},
        "api_request_estimate": {
            "single_query_generation_max": len(records),
            "candidate_generation_max": len(records),
            "generation_requests_max": 2 * len(records),
            "note": "Each candidate-generation request asks for the configured batch (five by default). Retrieval embedding requests, if hybrid retrieval is enabled, are separate and depend on cache state.",
        },
        "latency_boundaries": {
            "single_generation": "Wall time inside the one-query generation call.",
            "single_validation_execution": "SQL guard plus predicted SQL execution and result comparison; zero when generation fails.",
            "candidate_generation": "Wall time inside one batched candidate-generation call.",
            "candidate_validation_execution_voting": "Candidate validation, SQLite execution, result grouping, and winner selection.",
            "total": "Per-question wall time from schema preparation through both generation paths and result evaluation; excludes process startup and report writing.",
        },
        "result_equivalence": "SQL result values are compared by position; gold ORDER BY preserves sequence, otherwise a duplicate-preserving multiset is used. Agreement is not correctness evidence without gold-result comparison.",
        "results_are_synthetic_only": True,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    details_path.parent.mkdir(parents=True, exist_ok=True)
    details_path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in results), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--details", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--provider")
    parser.add_argument("--candidates", type=int, default=5)
    arguments = parser.parse_args()
    dataset_path = arguments.dataset.resolve()
    report_path = arguments.report or Path("evaluation_runs") / "benchmark-report.json"
    details_path = arguments.details or Path("evaluation_runs") / "benchmark-details.jsonl"
    report = evaluate_text_to_sql_benchmark(dataset_path, report_path, details_path, arguments.model, arguments.provider, arguments.candidates)
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
