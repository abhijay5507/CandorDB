import os
from functools import lru_cache
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from candordb.generation import GenerationError, generate_sql
from candordb.guard import validate_select

MAX_RESULT_ROWS = 100
MAX_SCHEMA_COLUMNS = 500
STATEMENT_TIMEOUT_MS = 3000

app = FastAPI(title="CandorDB", version="0.1.0")


class QueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=10000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


def get_database_url() -> str:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")
    return database_url


@lru_cache(maxsize=1)
def get_database_engine(database_url: str) -> Engine:
    return create_engine(database_url, connect_args={"connect_timeout": 3})


def get_schema_context() -> str:
    schema_query = (
        "SELECT table_name, column_name, data_type "
        "FROM information_schema.columns "
        "WHERE table_schema = 'public' "
        "ORDER BY table_name, ordinal_position "
        "LIMIT :row_limit"
    )

    try:
        with get_database_engine(get_database_url()).connect() as connection:
            connection.exec_driver_sql("SET TRANSACTION READ ONLY")
            connection.exec_driver_sql(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT_MS}ms'")
            rows = connection.execute(
                text(schema_query), {"row_limit": MAX_SCHEMA_COLUMNS + 1}
            ).fetchall()
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Could not read database schema") from exc

    if not rows:
        raise HTTPException(status_code=422, detail="No tables are available in the public schema")
    if len(rows) > MAX_SCHEMA_COLUMNS:
        raise HTTPException(status_code=422, detail="Database schema exceeds the supported size")

    tables: dict[str, list[str]] = {}
    for table_name, column_name, data_type in rows:
        tables.setdefault(table_name, []).append(f"{column_name} ({data_type})")

    return "\n".join(f"{name}: {', '.join(columns)}" for name, columns in tables.items())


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
    schema = get_schema_context()
    try:
        sql = generate_sql(request.question, schema, dialect="postgres")
    except GenerationError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc

    try:
        validate_select(sql, dialect="postgres", allowed_schema="public")
    except ValueError as exc:
        raise HTTPException(status_code=502, detail="Generated SQL failed safety validation") from exc

    try:
        result = execute_query(sql)
    except HTTPException as exc:
        if exc.status_code == 400:
            raise HTTPException(status_code=502, detail="Generated SQL could not be executed") from exc
        raise

    return {"question": request.question, "sql": sql, **result}
