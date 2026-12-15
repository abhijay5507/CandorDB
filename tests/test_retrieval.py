import pytest

from candordb.retrieval import retrieval_metrics, retrieve_schema_context, tokenize


def test_retrieves_matching_table_and_foreign_key_neighbor() -> None:
    tables = {
        "orders": [("id", "integer"), ("customer_id", "integer"), ("total", "numeric")],
        "customers": [("id", "integer"), ("name", "text")],
        "audit_log": [("id", "integer"), ("event", "text")],
    }
    relationships = [("orders", "customers")]

    context = retrieve_schema_context("show order total", tables, relationships)

    assert "orders: id (integer), customer_id (integer), total (numeric)" in context
    assert "customers: id (integer), name (text)" in context
    assert "audit_log" not in context
    assert "Foreign keys: orders -> customers" in context


def test_retrieval_is_deterministic() -> None:
    tables = {
        "zebra": [("value", "text")],
        "alpha": [("value", "text")],
    }

    first = retrieve_schema_context("value", tables, [])
    second = retrieve_schema_context("value", tables, [])

    assert first == second
    assert first.index("alpha") < first.index("zebra")


@pytest.mark.parametrize("question", ["the and for", "???"])
def test_rejects_questions_without_retrievable_terms(question: str) -> None:
    with pytest.raises(ValueError):
        retrieve_schema_context(question, {"items": [("id", "integer")]}, [])


def test_tokenize_splits_compound_names_and_ignores_common_terms() -> None:
    assert tokenize("Show OrderLineItems by CustomerID") == {
        "order",
        "line",
        "items",
        "customer",
        "id",
    }


def test_retrieval_metrics_measure_precision_recall_and_rank() -> None:
    metrics = retrieval_metrics(["orders", "products", "customers"], {"customers", "orders"})

    assert metrics == {"precision": 2 / 3, "recall": 1.0, "reciprocal_rank": 1.0}
