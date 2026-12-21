import pytest

from candordb.retrieval import (
    _SCHEMA_EMBEDDING_CACHE,
    cosine_similarity,
    retrieval_metrics,
    retrieve_schema_context,
    retrieve_table_names,
    tokenize,
)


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
        "item",
        "client",
        "id",
    }


@pytest.mark.parametrize(
    ("question", "identifier"),
    [
        ("order", "orders"),
        ("customers", "customer"),
        ("products", "product"),
        ("category", "categories"),
        ("sale", "sales"),
    ],
)
def test_singular_and_plural_tokens_match(question: str, identifier: str) -> None:
    assert tokenize(question) == tokenize(identifier)


@pytest.mark.parametrize("word", ["status", "analysis", "business", "series", "species"])
def test_non_plural_words_remain_unchanged(word: str) -> None:
    assert tokenize(word) == {word}


def test_retrieves_plural_table_for_singular_question_word() -> None:
    context = retrieve_schema_context("Find order details", {"orders": [("id", "integer")]}, [])

    assert context == "orders: id (integer)"


def test_retrieval_metrics_measure_precision_recall_and_rank() -> None:
    metrics = retrieval_metrics(["orders", "products", "customers"], {"customers", "orders"})

    assert metrics == {"precision": 2 / 3, "recall": 1.0, "reciprocal_rank": 1.0}


@pytest.mark.parametrize(
    ("question", "identifier"),
    [("revenue", "income"), ("earnings", "revenue"), ("customer", "client"), ("product", "item")],
)
def test_synonyms_match_in_both_directions(question: str, identifier: str) -> None:
    assert tokenize(question) == tokenize(identifier)


def test_ambiguous_unmapped_terms_do_not_match() -> None:
    with pytest.raises(ValueError):
        retrieve_table_names("account", {"customer": [("id", "integer")]}, [])


@pytest.mark.parametrize("question", ["custmer", "prodcut"])
def test_fuzzy_matching_finds_small_spelling_errors(question: str) -> None:
    tables = {"customers": [("id", "integer")], "products": [("id", "integer")]}

    assert retrieve_table_names(question, tables, []) == [
        "customers" if question == "custmer" else "products"
    ]


def test_fuzzy_matching_ignores_short_and_distant_tokens() -> None:
    tables = {"catalogue": [("id", "integer")]}

    with pytest.raises(ValueError):
        retrieve_table_names("cat", tables, [])
    with pytest.raises(ValueError):
        retrieve_table_names("completely", tables, [])


def test_fuzzy_match_ranks_below_exact_keyword_match() -> None:
    tables = {
        "orders": [("id", "integer")],
        "customers": [("id", "integer")],
    }

    assert retrieve_table_names("order custmer", tables, []) == ["orders", "customers"]


def test_cosine_similarity_handles_valid_and_invalid_vectors() -> None:
    assert cosine_similarity((1.0, 0.0), (0.5, 0.5)) == pytest.approx(0.70710678)
    assert cosine_similarity((), (1.0,)) == 0.0
    assert cosine_similarity((1.0,), (1.0, 0.0)) == 0.0
    assert cosine_similarity((0.0,), (1.0,)) == 0.0


def test_hybrid_retrieves_semantic_only_matches_and_uses_query_task_type() -> None:
    calls = []
    tables = {
        "ledger_entries": [("entry_id", "integer")],
        "shipping_records": [("record_id", "integer")],
    }

    def embedder(texts: list[str], model: str, task_type: str) -> list[list[float]]:
        calls.append((texts, model, task_type))
        if task_type == "RETRIEVAL_DOCUMENT":
            return [[1.0, 0.0] if "ledger_entries" in text else [0.0, 1.0] for text in texts]
        return [[1.0, 0.0] for _ in texts]

    assert retrieve_table_names("money movement", tables, [], "hybrid", embedder=embedder) == ["ledger_entries"]
    assert calls[0][2] == "RETRIEVAL_DOCUMENT"
    assert calls[1][2] == "RETRIEVAL_QUERY"


def test_hybrid_equal_semantic_scores_use_stable_name_order() -> None:
    tables = {"zebra": [("id", "integer")], "alpha": [("id", "integer")]}

    def embedder(texts: list[str], model: str, task_type: str) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    assert retrieve_table_names("unmatched", tables, [], "hybrid", embedder=embedder) == ["alpha", "zebra"]


def test_hybrid_rank_favors_lexical_match_over_semantic_match() -> None:
    tables = {
        "orders": [("id", "integer")],
        "ledger_entries": [("entry_id", "integer")],
    }

    def embedder(texts: list[str], model: str, task_type: str) -> list[list[float]]:
        if task_type == "RETRIEVAL_DOCUMENT":
            return [[0.8, 0.6] if "ledger_entries" in text else [0.7, 0.7] for text in texts]
        return [[1.0, 0.0]]

    result = retrieve_table_names("order", tables, [], "hybrid", embedder=embedder)

    assert result[0] == "orders"


def test_embedding_failure_falls_back_to_lexical_retrieval() -> None:
    tables = {"orders": [("id", "integer")], "customers": [("id", "integer")]}

    def fail_embedding(texts: list[str], model: str, task_type: str) -> list[list[float]]:
        raise TimeoutError("request timeout")

    assert retrieve_table_names("order", tables, [], "hybrid", embedder=fail_embedding) == ["orders"]


def test_schema_embeddings_are_reused_and_invalidated() -> None:
    _SCHEMA_EMBEDDING_CACHE.clear()
    calls = []
    tables = {"ledger_entries": [("id", "integer")]}

    def embedder(texts: list[str], model: str, task_type: str) -> list[list[float]]:
        calls.append((texts, task_type))
        return [[1.0, 0.0] for _ in texts]

    retrieve_table_names("money", tables, [], "hybrid", embedder=embedder)
    retrieve_table_names("transfer", tables, [], "hybrid", embedder=embedder)
    assert sum(task == "RETRIEVAL_DOCUMENT" for _, task in calls) == 1
    assert sum(task == "RETRIEVAL_QUERY" for _, task in calls) == 2

    changed_tables = {"ledger_entries": [("id", "integer"), ("amount", "numeric")]}
    retrieve_table_names("money", changed_tables, [], "hybrid", embedder=embedder)
    assert sum(task == "RETRIEVAL_DOCUMENT" for _, task in calls) == 2


def test_schema_embedding_cache_is_bounded() -> None:
    _SCHEMA_EMBEDDING_CACHE.clear()

    def embedder(texts: list[str], model: str, task_type: str) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    for index in range(12):
        tables = {f"table_{index}": [("id", "integer")]}
        retrieve_table_names("unmatched", tables, [], "hybrid", embedder=embedder)

    assert len(_SCHEMA_EMBEDDING_CACHE) == 8


def test_invalid_embedding_vectors_fall_back_to_lexical_retrieval() -> None:
    tables = {"orders": [("id", "integer")]}

    def invalid_embedding(texts: list[str], model: str, task_type: str) -> list[list[float]]:
        return [[float("nan"), 1.0] for _ in texts]

    assert retrieve_table_names("order", tables, [], "hybrid", embedder=invalid_embedding) == ["orders"]


def test_retrieval_mode_configuration_is_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    tables = {"orders": [("id", "integer")]}
    monkeypatch.setenv("CANDORDB_RETRIEVAL_MODE", "unknown")

    with pytest.raises(ValueError, match="lexical.*hybrid"):
        retrieve_schema_context("order", tables, [])

    monkeypatch.setenv("CANDORDB_RETRIEVAL_MODE", "lexical")
    monkeypatch.setenv("CANDORDB_EMBEDDING_MODEL", " ")
    with pytest.raises(ValueError, match="cannot be empty"):
        retrieve_schema_context("order", tables, [])


def test_retrieval_evaluation_fixture_reports_precision_recall_and_mrr() -> None:
    tables = {
        "orders": [("id", "integer"), ("total", "numeric")],
        "customers": [("id", "integer"), ("email", "text")],
        "products": [("id", "integer"), ("sku", "text")],
    }
    fixture = [
        ("order total", {"orders"}),
        ("customer email", {"customers"}),
        ("product sku", {"products"}),
    ]
    lexical_values = []
    hybrid_values = []
    for question, relevant in fixture:
        ranked = retrieve_table_names(question, tables, [])
        lexical_values.append(retrieval_metrics(ranked, relevant))

        def embedder(texts: list[str], model: str, task_type: str) -> list[list[float]]:
            if task_type == "RETRIEVAL_DOCUMENT":
                return [
                    [1.0, 0.0, 0.0] if "orders" in text
                    else [0.0, 1.0, 0.0] if "customers" in text
                    else [0.0, 0.0, 1.0]
                    for text in texts
                ]
            query_term = tokenize(texts[0])
            index = 0 if "order" in query_term else 1 if "client" in query_term else 2
            return [[float(index == dimension) for dimension in range(3)]]

        hybrid_ranked = retrieve_table_names(question, tables, [], "hybrid", embedder=embedder)
        hybrid_values.append(retrieval_metrics(hybrid_ranked, relevant))

    for values in (lexical_values, hybrid_values):
        assert sum(value["precision"] for value in values) / len(values) == pytest.approx(1.0)
        assert sum(value["recall"] for value in values) / len(values) == 1.0
        assert sum(value["reciprocal_rank"] for value in values) / len(values) == 1.0


def test_retrieval_stays_within_twelve_tables() -> None:
    tables = {f"orders_{index}": [("total", "numeric")] for index in range(20)}

    assert len(retrieve_table_names("order total", tables, [])) == 12
