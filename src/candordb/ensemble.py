import hashlib
import json
import re
from typing import Any, Callable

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


def _has_order_by(sql: str, dialect: str) -> bool:
    statement = parse_one(sql, read=dialect)
    return isinstance(statement, exp.Select) and statement.args.get("order") is not None


def _candidate_record(candidate_id: str, sql: str, success: bool, result: dict[str, Any] | None = None, error: str | None = None, stage: str | None = None, group: str | None = None, repair_hint: str | None = None) -> dict[str, Any]:
    return {
        "candidate_id": candidate_id,
        "sql": sql,
        "success": success,
        "stage": stage,
        "error": error,
        "repair_hint": repair_hint,
        "result": result,
        "group": group,
    }


def run_candidates(
    candidates: list[str],
    execute: Callable[[str], dict[str, Any]],
    dialect: str,
    repair: Callable[[str], str] | None = None,
    retrieval_overlap: float = 0.0,
    retrieval_context: str = "",
) -> dict[str, Any]:
    unique = list(dict.fromkeys(sql.strip() for sql in candidates if isinstance(sql, str) and sql.strip()))
    evaluated = []
    attempts = []
    result_groups: dict[str, list[dict[str, Any]]] = {}
    for index, sql in enumerate(unique, start=1):
        stage = "validation"
        try:
            validate_select(sql, dialect=dialect, allowed_schema="public" if dialect == "postgres" else None)
            stage = "execution"
            result = execute(sql)
            key = canonical_result(result.get("rows", []), ordered=_has_order_by(sql, dialect))
            if result.get("truncated"):
                key += sql
            candidate = _candidate_record(f"candidate-{index}", sql, True, result=result, group=key)
            evaluated.append(candidate)
            attempts.append(candidate)
            result_groups.setdefault(key, []).append(candidate)
        except Exception as exc:
            attempts.append(_candidate_record(
                f"candidate-{index}", sql, False, error=type(exc).__name__, stage=stage,
                repair_hint=_safe_failure_hint(exc, stage),
            ))

    repaired = False
    if not evaluated and repair is not None:
        repaired = True
        sql = "<repair>"
        stage = "repair"
        try:
            error_summary = _repair_error_summary(attempts)
            sql = repair(error_summary)
            stage = "validation"
            validate_select(sql, dialect=dialect, allowed_schema="public" if dialect == "postgres" else None)
            stage = "execution"
            result = execute(sql)
            key = canonical_result(result.get("rows", []), ordered=_has_order_by(sql, dialect))
            if result.get("truncated"):
                key += sql
            candidate = _candidate_record("repair", sql, True, result=result, group=key)
            evaluated.append(candidate)
            attempts.append(candidate)
            result_groups.setdefault(key, []).append(candidate)
        except Exception as exc:
            attempts.append(_candidate_record(
                "repair", sql, False, error=type(exc).__name__, stage=stage,
                repair_hint=_safe_failure_hint(exc, stage),
            ))

    winner = None
    tie = False
    if evaluated:
        largest = max(len(group) for group in result_groups.values())
        winning_groups = [group for group in result_groups.values() if len(group) == largest]
        tie = len(winning_groups) > 1
        winner = None if tie else winning_groups[0][0]

    retrieved_tables = {name.casefold() for name in re.findall(r"(?m)^([a-zA-Z_][a-zA-Z0-9_]*):", retrieval_context)}
    candidate_count = max(len(unique) + int(repaired), len(attempts))
    features = []
    for candidate in attempts:
        try:
            table_names = {table.name.casefold() for table in parse_one(candidate["sql"], read=dialect).find_all(exp.Table)}
        except Exception:
            table_names = set()
        overlap = len(table_names & retrieved_tables) / len(table_names) if table_names else retrieval_overlap
        group_size = len(result_groups[candidate["group"]]) if candidate["group"] is not None else 0
        feature_values = candidate_features(
            candidate["sql"],
            candidate["success"],
            group_size,
            candidate_count,
            overlap,
            (candidate["result"] or {}).get("rows", []),
        )
        features.append({"candidate_id": candidate["candidate_id"], **feature_values})

    group_ids = {key: hashlib.sha256(key.encode()).hexdigest()[:12] for key in result_groups}
    diagnostics = []
    for candidate in attempts:
        diagnostics.append({
            **candidate,
            "group": group_ids.get(candidate["group"]),
            "group_size": len(result_groups.get(candidate["group"], [])),
        })

    return {
        "candidates": [
            {**candidate, "group": group_ids[candidate["group"]]}
            for candidate in evaluated
        ],
        "attempts": diagnostics,
        "winner": winner,
        "tie": tie,
        "features": features,
        "repair_attempted": repaired,
    }


def _repair_error_summary(attempts: list[dict[str, Any]]) -> str:
    failures = [attempt["repair_hint"] for attempt in attempts if not attempt["success"]]
    return " ".join(failures[:5]) or "No candidate query completed successfully."


def _safe_failure_hint(error: Exception, stage: str) -> str:
    if stage == "validation":
        return "SQL validation rejected a candidate."
    if getattr(error, "status_code", None) == 504:
        return "A candidate exceeded the database execution time limit."
    if getattr(error, "status_code", None) == 400:
        return "The database rejected a candidate query."
    return f"Candidate execution failed ({type(error).__name__})."
