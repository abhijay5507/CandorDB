import os
from typing import Any

import psycopg
from fastapi import FastAPI, HTTPException
from psycopg.errors import QueryCanceled
from pydantic import BaseModel, Field
from sqlglot import exp, parse
from sqlglot.errors import ParseError

MAX_RESULT_ROWS = 100
STATEMENT_TIMEOUT_MS = 3000
BLOCKED_FUNCTIONS = {
    "PG_ADVISORY_LOCK",
    "PG_ADVISORY_LOCK_SHARED",
    "PG_ADVISORY_XACT_LOCK",
    "PG_ADVISORY_XACT_LOCK_SHARED",
    "PG_CANCEL_BACKEND",
    "PG_CREATE_LOGICAL_REPLICATION_SLOT",
    "PG_CREATE_PHYSICAL_REPLICATION_SLOT",
    "PG_CREATE_RESTORE_POINT",
    "PG_DROP_REPLICATION_SLOT",
    "PG_LOGICAL_EMIT_MESSAGE",
    "PG_NOTIFY",
    "PG_RELOAD_CONF",
    "PG_REPLICATION_ORIGIN_ADVANCE",
    "PG_ROTATE_LOGFILE",
    "PG_SLEEP",
    "PG_SLEEP_FOR",
    "PG_SLEEP_UNTIL",
    "PG_TERMINATE_BACKEND",
    "SET_CONFIG",
    "NEXTVAL",
    "SETVAL",
    "LO_EXPORT",
    "LO_IMPORT",
}

app = FastAPI(title="CandorDB", version="0.1.0")


class QueryRequest(BaseModel):
    sql: str = Field(min_length=1, max_length=10000)


def validate_query(sql: str) -> None:
    try:
        statements = parse(sql, read="postgres")
    except ParseError as exc:
        raise HTTPException(status_code=400, detail="Invalid SQL") from exc

    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise HTTPException(status_code=400, detail="Only one SELECT statement is allowed")

    statement = statements[0]
    if statement.args.get("into") or statement.args.get("locks"):
        raise HTTPException(status_code=400, detail="SELECT INTO and row locks are not allowed")

    forbidden = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Command)
    if any(isinstance(node, forbidden) for node in statement.walk()):
        raise HTTPException(status_code=400, detail="Only read-only SELECT queries are allowed")

    for table in statement.find_all(exp.Table):
        if table.db and table.db.casefold() != "public":
            raise HTTPException(status_code=400, detail="Only tables in the public schema are allowed")

    for function in statement.find_all(exp.Func):
        function_names = {function.sql_name().upper(), function.name.upper()}
        if function_names & BLOCKED_FUNCTIONS:
            raise HTTPException(status_code=400, detail="Query uses a restricted function")


def execute_query(sql: str) -> dict[str, Any]:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")

    try:
        with psycopg.connect(database_url, connect_timeout=3) as connection:
            connection.execute("SET TRANSACTION READ ONLY")
            connection.execute(f"SET LOCAL statement_timeout = '{STATEMENT_TIMEOUT_MS}ms'") # type: ignore
            with connection.cursor() as cursor:
                cursor.execute(sql) # type: ignore
                rows = cursor.fetchmany(MAX_RESULT_ROWS + 1)
                columns = [column.name for column in cursor.description] # type: ignore
    except QueryCanceled as exc:
        raise HTTPException(status_code=504, detail="Query exceeded the execution time limit") from exc
    except psycopg.Error as exc:
        raise HTTPException(status_code=400, detail="Database rejected the query") from exc

    truncated = len(rows) > MAX_RESULT_ROWS
    rows = rows[:MAX_RESULT_ROWS]
    return {
        "columns": columns,
        "rows": [dict(zip(columns, row)) for row in rows],
        "truncated": truncated,
    }


@app.get("/health")
def health() -> dict[str, str]:
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise HTTPException(status_code=503, detail="DATABASE_URL is not configured")

    try:
        with psycopg.connect(database_url, connect_timeout=3) as connection:
            connection.execute("SELECT 1")
    except psycopg.Error as exc:
        raise HTTPException(status_code=503, detail="Database is unavailable") from exc

    return {"status": "ok", "database": "ok"}


@app.post("/v1/query")
def query(request: QueryRequest) -> dict[str, Any]:
    validate_query(request.sql)
    return execute_query(request.sql)
