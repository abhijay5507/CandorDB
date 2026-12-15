import hashlib
import json
import re
from typing import Any, Callable  # noqa: UP035

from sqlglot import exp, parse_one

from candordb.guard import validate_select


def canonical_result(rows: list[dict[str, Any]], ordered: bool) -> str:
    encoded = [json.dumps(row, sort_keys=True, default=str, ensure_ascii=False) for row in rows]
    if not ordered:
        encoded.sort()
    return json.dumps(encoded, ensure_ascii=False)


def candidate_features(sql: str, successful: bool, group_size: int, candidate_count: int, retrieval_overlap: float = 0.0, result_rows: list[dict[str, Any]] | None = None) -> dict[str, float]:
    normalized = re.sub(r"\s+", " ", sql.strip().casefold())
    encoded_rows = [json.dumps(row, sort_keys=True, default=str, ensure_ascii=False) for row in result_rows or []]
    return {
        "execution_success": float(successful),
        "group_agreement": group_size / max(candidate_count, 1),
        "duplicate_rate": 1.0 - len(set(encoded_rows)) / max(len(encoded_rows), 1),
        "sql_length": min(len(normalized), 10000) / 10000,
        "join_count": float(normalized.count(" join ")),
        "subquery_count": float(normalized.count("select ") - 1),
        "retrieval_overlap": max(0.0, min(1.0, retrieval_overlap)),
    }


def run_candidates(
    candidates: list[str],
    execute: Callable[[str], dict[str, Any]],
    dialect: str,
    repair: Callable[[], str] | None = None,
    retrieval_overlap: float = 0.0,
    retrieval_context: str = "",
) -> dict[str, Any]:
    unique = list(dict.fromkeys(sql.strip() for sql in candidates if isinstance(sql, str) and sql.strip()))
    evaluated = []
    attempts = []
    result_groups: dict[str, list[dict[str, Any]]] = {}
    errors = []
    for sql in unique:
        try:
            validate_select(sql, dialect=dialect, allowed_schema="public" if dialect == "postgres" else None)
            result = execute(sql)
            key = canonical_result(result.get("rows", []), ordered=False)
            if result.get("truncated"):
                key += sql
            candidate = {"sql": sql, "result": result, "group": key, "success": True}
            evaluated.append(candidate)
            attempts.append(candidate)
            result_groups.setdefault(key, []).append(candidate)
        except Exception as exc:
            attempts.append({"sql": sql, "result": {"rows": []}, "group": None, "success": False})
            errors.append({"sql": sql, "error": type(exc).__name__})

    repaired = False
    if not evaluated and repair is not None:
        repaired = True
        sql = "<repair>"
        try:
            sql = repair()
            validate_select(sql, dialect=dialect, allowed_schema="public" if dialect == "postgres" else None)
            result = execute(sql)
            key = canonical_result(result.get("rows", []), ordered=False)
            if result.get("truncated"):
                key += sql
            candidate = {"sql": sql, "result": result, "group": key, "success": True}
            evaluated.append(candidate)
            attempts.append(candidate)
            result_groups.setdefault(key, []).append(candidate)
        except Exception as exc:
            attempts.append({"sql": sql, "result": {"rows": []}, "group": None, "success": False})
            errors.append({"sql": sql, "error": type(exc).__name__})

    winner = None
    tie = False
    if evaluated:
        largest = max(len(group) for group in result_groups.values())
        winning_groups = [group for group in result_groups.values() if len(group) == largest]
        tie = len(winning_groups) > 1
        winner = None if tie else winning_groups[0][0]
    feature_rows = []
    count = max(len(unique) + int(repaired), len(attempts))
    retrieved_tables = {name.casefold() for name in re.findall(r"(?m)^([a-zA-Z_][a-zA-Z0-9_]*):", retrieval_context)}
    for candidate in attempts:
        try:
            table_names = {table.name.casefold() for table in parse_one(candidate["sql"], read=dialect).find_all(exp.Table)}
        except Exception:
            table_names = set()
        overlap = len(table_names & retrieved_tables) / len(table_names) if table_names else retrieval_overlap
        group_size = len(result_groups[candidate["group"]]) if candidate["group"] is not None else 0
        feature_rows.append(candidate_features(candidate["sql"], candidate["success"], group_size, count, overlap, candidate["result"].get("rows", [])))
    if not evaluated:
        return {"candidates": [], "winner": None, "tie": False, "features": feature_rows, "errors": errors, "repair_attempted": repaired}
    return {
        "candidates": [{"sql": item["sql"], "result": item["result"], "group": hashlib.sha256(item["group"].encode()).hexdigest()} for item in evaluated],
        "winner": winner,
        "tie": tie,
        "features": feature_rows,
        "errors": errors,
        "repair_attempted": repaired,
    }
