from candordb.ensemble import canonical_result, run_candidates


def test_candidates_are_deduplicated_and_grouped_by_results() -> None:
    calls = []

    def execute(sql):
        calls.append(sql)
        return {"rows": [{"count": 3}], "columns": ["count"], "truncated": False}

    outcome = run_candidates(["SELECT 3", "SELECT 3", "SELECT 3 AS value"], execute, "postgres")

    assert calls == ["SELECT 3", "SELECT 3 AS value"]
    assert outcome["winner"]["sql"] == "SELECT 3"
    assert outcome["features"][0]["group_agreement"] == 1.0


def test_tied_results_abstain() -> None:
    outcome = run_candidates(
        ["SELECT 1", "SELECT 2"],
        lambda sql: {"rows": [{"value": sql[-1]}]},
        "postgres",
    )

    assert outcome["tie"] is True
    assert outcome["winner"] is None


def test_tie_diagnostics_map_candidate_sql_results_and_features() -> None:
    results = {
        "SELECT 1 AS value": {"rows": [{"value": 1}], "columns": ["value"], "truncated": False},
        "SELECT 2 AS value": {"rows": [{"value": 1}], "columns": ["value"], "truncated": False},
        "SELECT 3 AS value": {"rows": [{"value": 2}], "columns": ["value"], "truncated": False},
        "SELECT 4 AS value": {"rows": [{"value": 2}], "columns": ["value"], "truncated": False},
        "SELECT 5 AS value": {"rows": [{"value": 3}], "columns": ["value"], "truncated": False},
    }

    outcome = run_candidates(list(results), results.__getitem__, "postgres")

    assert outcome["tie"] is True
    assert [candidate["candidate_id"] for candidate in outcome["attempts"]] == [
        "candidate-1", "candidate-2", "candidate-3", "candidate-4", "candidate-5"
    ]
    for candidate, features in zip(outcome["attempts"], outcome["features"], strict=True):
        assert candidate["candidate_id"] == features["candidate_id"]
        assert candidate["result"]["rows"] == results[candidate["sql"]]["rows"]
        expected_group_size = 1 if candidate["candidate_id"] == "candidate-5" else 2
        assert candidate["group_size"] == expected_group_size


def test_ordered_results_are_not_grouped_when_row_order_differs() -> None:
    def execute(sql):
        rows = [{"value": 1}, {"value": 2}] if "ASC" in sql else [{"value": 2}, {"value": 1}]
        return {"rows": rows, "columns": ["value"], "truncated": False}

    outcome = run_candidates(
        [
            "SELECT value FROM public.items ORDER BY value ASC",
            "SELECT value FROM public.items ORDER BY value DESC",
        ],
        execute,
        "postgres",
    )

    assert outcome["winner"] is None
    assert outcome["tie"] is True
    assert len({candidate["group"] for candidate in outcome["candidates"]}) == 2


def test_repair_runs_once_only_after_candidates_fail_and_is_revalidated() -> None:
    repairs = []
    executions = []

    def execute(sql):
        executions.append(sql)
        if sql == "SELECT FROM":
            raise RuntimeError("syntax")
        return {"rows": [], "columns": [], "truncated": False}

    outcome = run_candidates(["SELECT FROM"], execute, "postgres", repair=lambda error: repairs.append(error) or "SELECT 1")

    assert len(repairs) == 1
    assert "validation rejected" in repairs[0]
    assert executions == ["SELECT 1"]
    assert outcome["repair_attempted"] is True


def test_unsafe_repair_is_never_executed() -> None:
    executions = []
    outcome = run_candidates(["SELECT FROM"], lambda sql: executions.append(sql), "postgres", repair=lambda error: "DELETE FROM public.items")

    assert executions == []
    assert outcome["winner"] is None
    assert outcome["repair_attempted"] is True


def test_repair_receives_safe_failure_context_without_database_error_text() -> None:
    repair_context = []

    def execute(sql):
        raise RuntimeError("private value from a database row")

    outcome = run_candidates(
        ["SELECT 1"],
        execute,
        "postgres",
        repair=lambda error: repair_context.append(error) or "SELECT 1",
    )

    assert outcome["repair_attempted"] is True
    assert "RuntimeError" in repair_context[0]
    assert "private value" not in repair_context[0]


def test_repair_receives_safe_database_timeout_category() -> None:
    from fastapi import HTTPException

    repair_context = []
    outcome = run_candidates(
        ["SELECT 1"],
        lambda sql: (_ for _ in ()).throw(HTTPException(status_code=504, detail="Query exceeded the execution time limit")),
        "postgres",
        repair=lambda error: repair_context.append(error) or "SELECT 1",
    )

    assert "execution time limit" in repair_context[0]
    assert outcome["repair_attempted"] is True


def test_result_canonicalization_preserves_duplicates_and_optional_order() -> None:
    first = [{"v": 1}, {"v": 2}, {"v": 1}]
    second = [{"v": 1}, {"v": 1}, {"v": 2}]

    assert canonical_result(first, ordered=False) == canonical_result(second, ordered=False)
    assert canonical_result(first, ordered=True) != canonical_result(second, ordered=True)


def test_candidate_features_measure_retrieval_overlap() -> None:
    outcome = run_candidates(
        ["SELECT orders.id FROM orders JOIN customers ON orders.customer_id = customers.id"],
        lambda sql: {"rows": [], "columns": [], "truncated": False},
        "postgres",
        retrieval_context="orders: id, customer_id",
    )

    assert outcome["features"][0]["retrieval_overlap"] == 0.5


def test_failed_candidates_keep_failure_features() -> None:
    outcome = run_candidates(["SELECT 1"], lambda sql: (_ for _ in ()).throw(TimeoutError()), "postgres")

    assert outcome["features"][0]["execution_success"] == 0.0
    assert outcome["winner"] is None
    assert outcome["attempts"][0]["candidate_id"] == outcome["features"][0]["candidate_id"]
    assert outcome["attempts"][0]["stage"] == "execution"
    assert outcome["attempts"][0]["error"] == "TimeoutError"
