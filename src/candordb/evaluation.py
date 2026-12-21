import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from sqlalchemy import URL, create_engine, event, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlglot import exp, parse_one

from candordb.ensemble import run_candidates
from candordb.generation import GenerationError, generate_candidates, generate_sql
from candordb.guard import validate_select

MAX_EVALUATION_ROWS = 10000


def create_read_only_engine(database_path: Path) -> Engine:
    if not database_path.is_file():
        raise FileNotFoundError(f"SQLite database does not exist: {database_path}")

    engine = create_engine(
        URL.create("sqlite+pysqlite", database=str(database_path.resolve())),
        connect_args={"timeout": 3},
    )

    @event.listens_for(engine, "connect")
    def enable_read_only(connection: Any, record: Any) -> None:
        connection.execute("PRAGMA query_only = ON")

    return engine


def get_sqlite_schema(engine: Engine) -> str:
    inspector = inspect(engine)
    tables = inspector.get_table_names()
    if not tables:
        raise ValueError("SQLite database has no tables")

    definitions = []
    for table in tables:
        columns = inspector.get_columns(table)
        column_names = ", ".join(column["name"] for column in columns)
        definitions.append(f"{table}: {column_names}")
    return "\n".join(definitions)


def execute_sqlite(engine: Engine, sql: str, preserve_order: bool | None = None) -> tuple[str, ...] | Counter[str]:
    validate_select(sql, dialect="sqlite", allowed_schema="main")
    with engine.connect() as connection:
        result = connection.execute(text(sql))
        rows = result.fetchmany(MAX_EVALUATION_ROWS + 1)

    if len(rows) > MAX_EVALUATION_ROWS:
        raise ValueError("Query returned more than the evaluation row limit")

    encoded = [json.dumps(list(row), default=str, ensure_ascii=False) for row in rows]
    ordered = bool(parse_one(sql, read="sqlite").find(exp.Order)) if preserve_order is None else preserve_order
    return tuple(encoded) if ordered else Counter(encoded)


def load_dataset(path: Path) -> list[dict[str, str]]:
    records = []
    with path.open(encoding="utf-8") as dataset_file:
        for line_number, line in enumerate(dataset_file, start=1):
            if not line.strip():
                continue
            record = json.loads(line)
            required_fields = ("question", "database", "gold_sql")
            if not isinstance(record, dict) or not all(
                isinstance(record.get(key), str) and record[key] for key in required_fields
            ):
                raise ValueError(f"Invalid dataset row at line {line_number}")
            records.append(record)
    return records


def evaluate_dataset(
    dataset_path: Path,
    output_path: Path,
    model: str | None = None,
    provider: str | None = None,
) -> dict[str, int | float]:
    records = load_dataset(dataset_path)
    engines: dict[Path, Engine] = {}
    scores = []
    results: list[dict[str, Any]] = []

    try:
        for record in records:
            database_path = Path(record["database"])
            if not database_path.is_absolute():
                database_path = dataset_path.parent / database_path
            database_path = database_path.resolve()
            engine = engines.get(database_path)
            if engine is None:
                engine = create_read_only_engine(database_path)
                engines[database_path] = engine

            predicted_sql = None
            error = None
            correct = False
            try:
                schema = get_sqlite_schema(engine)
                predicted_sql = generate_sql(
                    record["question"],
                    schema,
                    dialect="sqlite",
                    model=model,
                    provider=provider,
                )
                gold_ordered = bool(parse_one(record["gold_sql"], read="sqlite").find(exp.Order))
                predicted_result = execute_sqlite(engine, predicted_sql, preserve_order=gold_ordered)
                gold_result = execute_sqlite(engine, record["gold_sql"], preserve_order=gold_ordered)
                correct = predicted_result == gold_result
            except (GenerationError, ValueError, SQLAlchemyError) as exc:
                error = str(exc)

            scores.append(correct)
            results.append(
                {
                    "question": record["question"],
                    "predicted_sql": predicted_sql,
                    "correct": correct,
                    "error": error,
                }
            )
    finally:
        for engine in engines.values():
            engine.dispose()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as result_file:
        for result in results:
            result_file.write(json.dumps(result, ensure_ascii=False) + "\n")

    correct_count = sum(scores)
    total_count = len(scores)
    return {
        "questions": total_count,
        "correct": correct_count,
        "execution_accuracy": correct_count / total_count if total_count else 0.0,
    }


def _candidate_rows(engine: Engine, sql: str) -> dict[str, Any]:
    validate_select(sql, dialect="sqlite", allowed_schema="main")
    with engine.connect() as connection:
        result = connection.execute(text(sql))
        columns = list(result.keys())
        rows = result.fetchmany(MAX_EVALUATION_ROWS + 1)
    if len(rows) > MAX_EVALUATION_ROWS:
        raise ValueError("Query returned more than the evaluation row limit")
    return {
        "columns": columns,
        "rows": [dict(row._mapping) for row in rows],
        "values": [list(row) for row in rows],
        "truncated": False,
    }


def _candidate_result(rows: list[list[Any]], ordered: bool) -> tuple[str, ...] | Counter[str]:
    encoded = [json.dumps(row, default=str, ensure_ascii=False) for row in rows]
    return tuple(encoded) if ordered else Counter(encoded)


def evaluate_candidate_dataset(
    dataset_path: Path,
    output_path: Path,
    model: str | None = None,
    provider: str | None = None,
    candidate_count: int = 5,
) -> dict[str, int | float]:
    if candidate_count < 1:
        raise ValueError("candidate_count must be at least one")

    records = load_dataset(dataset_path)
    engines: dict[Path, Engine] = {}
    results: list[dict[str, Any]] = []
    correct_count = 0

    try:
        for record in records:
            database_path = Path(record["database"])
            if not database_path.is_absolute():
                database_path = dataset_path.parent / database_path
            database_path = database_path.resolve()
            engine = engines.get(database_path)
            if engine is None:
                engine = create_read_only_engine(database_path)
                engines[database_path] = engine

            try:
                schema = get_sqlite_schema(engine)
                gold_ordered = bool(parse_one(record["gold_sql"], read="sqlite").find(exp.Order))
                gold_result = execute_sqlite(engine, record["gold_sql"], preserve_order=gold_ordered)
                sql_candidates = generate_candidates(
                    record["question"],
                    schema,
                    dialect="sqlite",
                    count=candidate_count,
                    model=model,
                    provider=provider,
                )
                outcome = run_candidates(
                    sql_candidates,
                    lambda sql: _candidate_rows(engine, sql),
                    "sqlite",
                    retrieval_context=schema,
                )
                feature_by_id = {item["candidate_id"]: item for item in outcome["features"]}
                winner_id = outcome["winner"]["candidate_id"] if outcome["winner"] else None
                for candidate in outcome["attempts"]:
                    candidate_result = candidate.get("result") or {}
                    correct = candidate["success"] and _candidate_result(
                        candidate_result.get("values", []), gold_ordered
                    ) == gold_result
                    correct_count += int(correct)
                    results.append({
                        "question": record["question"],
                        "database": str(database_path),
                        "candidate_id": candidate["candidate_id"],
                        "sql": candidate["sql"],
                        "execution_success": candidate["success"],
                        "error": candidate["error"],
                        "result_group": candidate["group"],
                        "group_size": candidate["group_size"],
                        "selected": candidate["candidate_id"] == winner_id,
                        "label_source": "benchmark",
                        "features": feature_by_id[candidate["candidate_id"]],
                        "label": int(correct),
                    })
            except (GenerationError, ValueError, SQLAlchemyError) as exc:
                results.append({
                    "question": record["question"],
                    "database": str(database_path),
                    "candidate_id": None,
                    "sql": None,
                    "execution_success": False,
                    "error": type(exc).__name__,
                    "result_group": None,
                    "group_size": 0,
                    "selected": False,
                    "label_source": "benchmark",
                    "features": None,
                    "label": None,
                })
    finally:
        for engine in engines.values():
            engine.dispose()

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as result_file:
        for result in results:
            result_file.write(json.dumps(result, ensure_ascii=False) + "\n")

    labeled_count = sum(result["label"] is not None for result in results)
    return {
        "questions": len(records),
        "candidates": labeled_count,
        "correct_candidates": correct_count,
        "candidate_accuracy": correct_count / labeled_count if labeled_count else 0.0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--model")
    parser.add_argument("--provider")
    parser.add_argument("--candidates", action="store_true")
    arguments = parser.parse_args()
    dataset_path = arguments.dataset.resolve()
    output_path = arguments.output or dataset_path.with_name("evaluation-results.jsonl")
    evaluator = evaluate_candidate_dataset if arguments.candidates else evaluate_dataset
    summary = evaluator(dataset_path, output_path, arguments.model, arguments.provider)
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
