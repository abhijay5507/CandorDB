import os
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from dotenv import load_dotenv
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from candordb.ensemble import run_candidates
from candordb.generation import GenerationError, generate_candidates, repair_sql
from candordb.guard import validate_select
from candordb import history
from candordb.retrieval import retrieve_schema_context

load_dotenv(Path(__file__).resolve().parents[2] / ".env")

MAX_RESULT_ROWS = 100
MAX_SCHEMA_COLUMNS = 500
STATEMENT_TIMEOUT_MS = 3000

app = FastAPI(
    title="CandorDB",
    version="0.1.0",
    telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False},
)


class QueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=10000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class FeedbackRequest(BaseModel):
    interaction_id: int = Field(gt=0)
    label: str
    confirmed: bool = False


def get_database_url() -> str:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    return database_url


@lru_cache(maxsize=1)
def get_database_engine(database_url: str) -> Engine:
    return create_engine(database_url, connect_args={"connect_timeout": 3})


def get_schema_context(question: str) -> str:
    schema_query = (
        "SELECT table_name, column_name, data_type "
        "FROM information_schema.columns "
        "WHERE table_schema = 'public' "
        "ORDER BY table_name, ordinal_position "
        "LIMIT :row_limit"
    )
    relationship_query = (
        "SELECT source.table_name, target.table_name "
        "FROM information_schema.table_constraints AS constraint_info "
        "JOIN information_schema.key_column_usage AS source "
        "ON source.constraint_schema = constraint_info.constraint_schema "
        "AND source.constraint_name = constraint_info.constraint_name "
        "AND source.table_name = constraint_info.table_name "
        "JOIN information_schema.constraint_column_usage AS target "
        "ON target.constraint_schema = constraint_info.constraint_schema "
        "AND target.constraint_name = constraint_info.constraint_name "
        "WHERE constraint_info.constraint_type = 'FOREIGN KEY' "
        "AND constraint_info.table_schema = 'public' "
        "AND target.table_schema = 'public'"
    )

    try:
        with get_database_engine(get_database_url()).connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT_MS}ms'")
            rows = connection.execute(
                text(schema_query), {"row_limit": MAX_SCHEMA_COLUMNS + 1}
            ).fetchall()
            relationships = connection.execute(text(relationship_query)).fetchall()
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Could not read database schema") from exc

    if not rows:
        raise HTTPException(status_code=422, detail="No tables are available in the public schema")
    if len(rows) > MAX_SCHEMA_COLUMNS:
        raise HTTPException(status_code=422, detail="Database schema exceeds the supported size")

    tables: dict[str, list[tuple[str, str]]] = {}
    for table_name, column_name, data_type in rows:
        tables.setdefault(table_name, []).append((column_name, data_type))

    try:
        return retrieve_schema_context(question, tables, relationships)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def execute_query(sql: str) -> dict[str, Any]:
    try:
        with get_database_engine(get_database_url()).connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT_MS}ms'")
            result = connection.exec_driver_sql(sql)
            rows = result.fetchmany(MAX_RESULT_ROWS + 1)
            columns = list(result.keys())
    except SQLAlchemyError as exc:
        if getattr(getattr(exc, "orig", None), "sqlstate", None) == "57014":
            raise HTTPException(status_code=504, detail="Query exceeded the execution time limit") from exc
        raise HTTPException(status_code=400, detail="Database rejected the query") from exc

    truncated = len(rows) > MAX_RESULT_ROWS
    rows = rows[:MAX_RESULT_ROWS]
    return {
        "columns": columns,
        "rows": [dict(row._mapping) for row in rows],
        "truncated": truncated,
    }


@app.get("/health")
def health() -> dict[str, str]:
    try:
        with get_database_engine(get_database_url()).connect() as connection:
            connection.exec_driver_sql("SELECT 1")
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc

    return {"status": "ok", "database": "ok"}


@app.post("/v1/query")
def query(request: QueryRequest) -> dict[str, Any]:
    try:
        validate_select(request.sql, dialect="postgres", allowed_schema="public")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return execute_query(request.sql)


@app.post("/v1/ask")
def ask(request: AskRequest) -> dict[str, Any]:
    schema = get_schema_context(request.question)
    try:
        candidates = generate_candidates(request.question, schema, dialect="postgres", count=5)
    except GenerationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    outcome = run_candidates(
        candidates,
        execute_query,
        "postgres",
        repair=lambda: repair_sql(request.question, schema, "postgres"),
        retrieval_context=schema,
    )
    winner = outcome["winner"]
    group_sizes = _group_sizes(outcome["candidates"])
    abstention_reason = None
    if winner is None:
        abstention_reason = (
            "The largest result groups tied."
            if outcome["tie"]
            else "No candidate query executed successfully."
        )
    response = {
        "question": request.question,
        "status": "abstain" if winner is None else "warning",
        "confidence": None,
        "agreement": max((len(group) for group in group_sizes.values()), default=0) / max(len(outcome["candidates"]), 1),
        "notice": "Uncalibrated estimate. Review the SQL and results; CandorDB has not verified correctness.",
        "abstention_reason": abstention_reason,
        "sql": winner["sql"] if winner else (outcome["candidates"][0]["sql"] if outcome["candidates"] else None),
        "rows": winner["result"]["rows"] if winner else [],
        "columns": winner["result"]["columns"] if winner else [],
        "truncated": winner["result"]["truncated"] if winner else False,
        "candidate_count": len(outcome["candidates"]),
        "attempted_count": len(outcome["attempts"]),
        "tie": outcome["tie"],
        "candidate_diagnostics": outcome["attempts"],
        "features": outcome["features"],
    }
    response["interaction_id"] = history.save_interaction(request.question, response)
    return response


@app.get("/v1/history")
def get_history(limit: int = 50) -> list[dict[str, Any]]:
    return history.list_history(limit)


@app.delete("/v1/history")
def delete_history() -> dict[str, str]:
    history.clear_history()
    return {"status": "cleared"}


@app.post("/v1/feedback")
def feedback(request: FeedbackRequest) -> dict[str, Any]:
    try:
        history.save_feedback(request.interaction_id, request.label, request.confirmed)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "saved", "confirmed": request.confirmed and request.label != "unsure"}


@app.get("/")
def home() -> dict[str, str]:
    return {"application": "CandorDB", "interface": "terminal", "command": "candordb"}


def _group_sizes(candidates: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for candidate in candidates:
        groups.setdefault(candidate["group"], []).append(candidate)
    return groups
