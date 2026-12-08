import json
from typing import Any

from candordb.generation.base import GenerationError
from candordb.guard import validate_select


def parse_sql_response(response_text: str | None, dialect: str) -> str:
    try:
        payload: Any = json.loads(response_text or "")
    except json.JSONDecodeError as exc:
        raise GenerationError("Provider returned malformed JSON") from exc

    if not isinstance(payload, dict) or set(payload) != {"sql"}:
        raise GenerationError("Provider response must contain only the sql field")

    sql = payload["sql"]
    if not isinstance(sql, str) or not sql.strip():
        raise GenerationError("Provider returned an empty SQL query")

    sql = sql.strip()
    try:
        validate_select(sql, dialect=dialect)
    except ValueError as exc:
        raise GenerationError("Provider returned invalid SQL") from exc

    return sql
