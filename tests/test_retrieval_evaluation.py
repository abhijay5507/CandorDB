from candordb.retrieval_evaluation import FIXTURE_PATH, _evaluate_mode, _load_fixture


def test_retrieval_fixture_has_multiple_schemas_and_at_least_thirty_questions() -> None:
    schemas, questions = _load_fixture(FIXTURE_PATH)

    assert len(schemas) >= 3
    assert len(questions) >= 30
    assert any(len(question["relevant_tables"]) > 1 for question in questions)
    assert all(set(question["relevant_tables"]).issubset(schemas[question["schema"]]["tables"]) for question in questions)
    question_text = " ".join(question["question"].casefold() for question in questions)
    assert "prodcut" in question_text
    assert "clients" in question_text
    assert "money moved between accounts" in question_text
    assert "list the names of agents" in question_text
    assert "recent activity" in question_text


def test_lexical_evaluation_reports_fixture_metrics_and_latency() -> None:
    schemas, questions = _load_fixture(FIXTURE_PATH)

    report = _evaluate_mode(schemas, questions, "lexical", "gemini-embedding-001")

    assert report["question_count"] == len(questions)
    assert 0.0 <= report["precision_at_5"] <= 1.0
    assert 0.0 <= report["recall_at_5"] <= 1.0
    assert 0.0 <= report["mrr"] <= 1.0
    assert report["mean_latency_ms"] > 0
