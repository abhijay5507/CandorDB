import argparse
import hashlib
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
from candordb.configuration import load_configuration
from candordb.ensemble import run_candidates
from candordb.generation import GenerationError, generate_candidates, generate_sql, get_generator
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


def _question_result(record: dict[str, Any], database_path: Path, engine: Engine, model: str | None, provider: str | None, candidate_count: int, progress: Any = None) -> dict[str, Any]:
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
    try:
        generator = get_generator(provider_name=provider, model_name=model)
    except GenerationError as error:
        result["single_error"] = _safe_error(error)
        result["single_generation_error"] = _safe_error(error)
        result["candidate_generation_error"] = _safe_error(error)
        result["latency_ms"] = {
            "single_generation": 0.0,
            "single_validation_execution": 0.0,
            "candidate_generation": 0.0,
            "candidate_validation_execution_voting": 0.0,
            "total": _milliseconds(total_start),
        }
        return result
    try:
        if progress is not None:
            progress("Starting single-query generation")
        single_generation_start = time.perf_counter()
        try:
            result["single_sql"] = generate_sql(
                record["question"], schema, "sqlite", model=model, provider=provider, generator=generator
            )
        except (GenerationError, ValueError, SQLAlchemyError) as error:
            result["single_error"] = _safe_error(error)
            result["single_generation_error"] = _safe_error(error)
        result["latency_ms"]["single_generation"] = _milliseconds(single_generation_start)
        if progress is not None:
            progress("Single-query generation completed")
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
        if progress is not None:
            progress("Starting candidate generation")
        candidate_generation_start = time.perf_counter()
        sql_candidates = []
        try:
            sql_candidates = generate_candidates(
                record["question"], schema, "sqlite", count=candidate_count, model=model, provider=provider,
                generator=generator,
            )
        except (GenerationError, ValueError, SQLAlchemyError) as error:
            result["candidate_generation_error"] = _safe_error(error)
        result["latency_ms"]["candidate_generation"] = _milliseconds(candidate_generation_start)
        result["candidate_generation_returned_count"] = len(sql_candidates)
        if progress is not None:
            progress("Candidate generation completed")
    finally:
        close = getattr(generator, "close", None)
        if close is not None:
            close()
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


def _record_id(record: dict[str, Any], index: int) -> str:
    return str(record.get("question_id") or f"question-{index + 1:04d}")


def _dataset_fingerprint(dataset_path: Path) -> str:
    return hashlib.sha256(dataset_path.read_bytes()).hexdigest()


def _read_details(details_path: Path) -> list[dict[str, Any]]:
    if not details_path.is_file():
        return []
    lines = details_path.read_bytes().splitlines()
    results = []
    for index, line in enumerate(lines):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            if index == len(lines) - 1:
                break
            raise ValueError("Benchmark details contain an invalid non-final JSONL record")
        if not isinstance(row, dict) or not isinstance(row.get("question_id"), str):
            raise ValueError("Benchmark details contain an invalid question record")
        results.append(row)
    return results


def _write_details(details_path: Path, results: list[dict[str, Any]]) -> None:
    details_path.parent.mkdir(parents=True, exist_ok=True)
    with details_path.open("w", encoding="utf-8", newline="\n") as file:
        for row in results:
            file.write(json.dumps(row, ensure_ascii=False) + "\n")
        file.flush()
        os.fsync(file.fileno())


def _append_detail(details_path: Path, row: dict[str, Any]) -> None:
    details_path.parent.mkdir(parents=True, exist_ok=True)
    with details_path.open("a", encoding="utf-8", newline="\n") as file:
        file.write(json.dumps(row, ensure_ascii=False) + "\n")
        file.flush()
        os.fsync(file.fileno())


def _write_report(report_path: Path, report: dict[str, Any]) -> None:
    report_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = report_path.with_name(report_path.name + ".tmp")
    temporary_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    temporary_path.replace(report_path)


def _report_data(
    records: list[dict[str, Any]],
    results: list[dict[str, Any]],
    database_count: int,
    run_config: dict[str, Any],
    status: str,
    scope_limit: int | None,
) -> dict[str, Any]:
    categories: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in results:
        categories[row["category"]].append(row)
    metrics = _metrics(results)
    selected_provider = run_config["provider"]
    return {
        "status": status,
        "dataset": run_config["dataset_path"],
        "dataset_version": records[0].get("dataset_version", "unspecified") if records else "unspecified",
        "dataset_sha256": run_config["dataset_sha256"],
        "question_count": len(results),
        "completed_question_count": len(results),
        "dataset_question_count": len(records),
        "database_schema_count": database_count,
        "provider": selected_provider,
        "model": run_config["model"],
        "candidate_count_requested": run_config["candidate_count"],
        "scope_limit": scope_limit,
        "run_config": run_config,
        "evaluation_timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "retrieval_mode": os.getenv("CANDORDB_RETRIEVAL_MODE", "lexical"),
        "single_query": {
            "execution_accuracy": metrics["single_query_execution_accuracy"],
            "correct": metrics["single_query_correct"],
            "questions": len(results),
        },
        "multiple_candidate": {
            key: value
            for key, value in metrics.items()
            if key not in {"single_query_correct", "single_query_execution_accuracy", "questions"}
        },
        "per_category": {category: _metrics(category_rows) for category, category_rows in sorted(categories.items())},
        "api_request_estimate": {
            "single_query_generation_max": len(results),
            "candidate_generation_max": len(results),
            "generation_requests_max": 2 * len(results),
            "note": "Each candidate-generation request asks for the configured batch. Retrieval embedding requests, if hybrid retrieval is enabled, are separate and depend on cache state.",
        },
        "latency_boundaries": {
            "single_generation": "Generation call and response parsing.",
            "single_validation_execution": "SQL guard plus predicted SQL execution and result comparison.",
            "candidate_generation": "One batched candidate-generation call and response parsing.",
            "candidate_validation_execution_voting": "Candidate validation, SQLite execution, result grouping, and winner selection.",
            "total": "Per-question wall time from schema preparation through both generation paths and result evaluation; excludes process startup and report writing.",
        },
        "result_equivalence": "SQL result values are compared by position; gold ORDER BY preserves sequence, otherwise a duplicate-preserving multiset is used. Agreement is not correctness evidence without gold-result comparison.",
        "results_are_synthetic_only": True,
    }


def evaluate_text_to_sql_benchmark(
    dataset_path: Path,
    report_path: Path,
    details_path: Path,
    model: str | None = None,
    provider: str | None = None,
    candidate_count: int = 5,
    resume: bool = False,
    limit: int | None = None,
    progress: bool = False,
) -> dict[str, Any]:
    if candidate_count < 1:
        raise ValueError("candidate_count must be at least one")
    if limit is not None and limit < 1:
        raise ValueError("limit must be at least one")
    records = evaluation.load_dataset(dataset_path)
    ids = [_record_id(record, index) for index, record in enumerate(records)]
    if len(ids) != len(set(ids)):
        raise ValueError("Dataset question IDs must be unique")
    for record, question_id in zip(records, ids, strict=True):
        record["question_id"] = question_id
    selected_provider = provider or os.getenv("AI_PROVIDER", "gemini")
    selected_model = model or (os.getenv("GEMINI_MODEL", "gemini-3.8-flash") if selected_provider.casefold() == "gemini" else "")
    run_config = {
        "dataset_path": str(dataset_path.resolve()),
        "dataset_sha256": _dataset_fingerprint(dataset_path),
        "provider": selected_provider,
        "model": selected_model,
        "candidate_count": candidate_count,
    }
    total = min(len(records), limit) if limit is not None else len(records)
    database_paths = {_resolve_database(dataset_path, record) for record in records[:total]}
    results = []
    completed_ids: set[str] = set()
    if resume:
        if not report_path.is_file() or not details_path.is_file():
            raise ValueError("Resume requires the existing benchmark report and details files.")
        previous_report = json.loads(report_path.read_text(encoding="utf-8"))
        if previous_report.get("run_config") != run_config:
            raise ValueError("Resume settings do not match the original dataset, provider, model, and candidate count.")
        loaded_results = _read_details(details_path)
        valid_ids = set(ids)
        if any(row["question_id"] not in valid_ids for row in loaded_results):
            raise ValueError("Benchmark details contain question IDs that are not in the current dataset.")
        results = []
        for row in loaded_results:
            if row["question_id"] not in completed_ids:
                completed_ids.add(row["question_id"])
                results.append(row)
        _write_details(details_path, results)
    else:
        _write_details(details_path, [])
    engines: dict[Path, Engine] = {}
    started = time.perf_counter()
    report = _report_data(records, results, len(database_paths), run_config, "in_progress", limit)
    _write_report(report_path, report)
    try:
        for database_path in sorted(database_paths):
            engines[database_path] = evaluation.create_read_only_engine(database_path)
        completed_this_run = len(completed_ids)
        for index, record in enumerate(records[:total]):
            question_id = record["question_id"]
            if question_id in completed_ids:
                continue
            database_path = _resolve_database(dataset_path, record)

            def emit(stage: str) -> None:
                if progress:
                    elapsed = time.perf_counter() - started
                    print(
                        f"[{index + 1}/{total}] {record.get('category', 'uncategorized')} - {question_id} - {stage} - elapsed={elapsed:.1f}s - completed={completed_this_run}",
                        flush=True,
                    )

            row = _question_result(
                record,
                database_path,
                engines[database_path],
                model,
                provider,
                candidate_count,
                emit,
            )
            _append_detail(details_path, row)
            results.append(row)
            completed_ids.add(question_id)
            completed_this_run += 1
            report = _report_data(records, results, len(database_paths), run_config, "in_progress", limit)
            _write_report(report_path, report)
            emit("Results saved")
        status = "completed"
    except KeyboardInterrupt:
        status = "interrupted"
    finally:
        for engine in engines.values():
            engine.dispose()
    report = _report_data(records, results, len(database_paths), run_config, status, limit)
    _write_report(report_path, report)
    if progress:
        print(f"Benchmark {status}. Report checkpoint: {report_path.resolve()}", flush=True)
        print(f"Benchmark details checkpoint: {details_path.resolve()}", flush=True)
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--details", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--provider")
    parser.add_argument("--candidates", type=int, default=5)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--limit", type=int)
    arguments = parser.parse_args()
    load_configuration()
    dataset_path = arguments.dataset.resolve()
    report_path = arguments.report or Path("evaluation_runs") / "benchmark-report.json"
    details_path = arguments.details or Path("evaluation_runs") / "benchmark-details.jsonl"
    report = evaluate_text_to_sql_benchmark(
        dataset_path,
        report_path,
        details_path,
        arguments.model,
        arguments.provider,
        arguments.candidates,
        arguments.resume,
        arguments.limit,
        progress=True,
    )
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
