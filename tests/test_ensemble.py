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


def test_repair_runs_once_only_after_candidates_fail_and_is_revalidated() -> None:
    repairs = []
    executions = []

    def execute(sql):
        executions.append(sql)
        if sql == "SELECT FROM":
            raise RuntimeError("syntax")
        return {"rows": [], "columns": [], "truncated": False}

    outcome = run_candidates(["SELECT FROM"], execute, "postgres", repair=lambda: repairs.append(1) or "SELECT 1")

    assert repairs == [1]
    assert executions == ["SELECT 1"]
    assert outcome["repair_attempted"] is True


def test_unsafe_repair_is_never_executed() -> None:
    executions = []
    outcome = run_candidates(["SELECT FROM"], lambda sql: executions.append(sql), "postgres", repair=lambda: "DELETE FROM public.items")

    assert executions == []
    assert outcome["winner"] is None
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
