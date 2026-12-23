import json
import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from sqlalchemy import create_engine, event

from candordb import configuration, evaluation, main
from candordb.generation import (
    GenerationError,
    ProviderConfigurationError,
    TransientGenerationError,
    generate_sql,
    get_generator,
)
from candordb.generation.providers import gemini


def mock_gemini_client(monkeypatch: pytest.MonkeyPatch, response_text: str | None = None) -> MagicMock:
    client = MagicMock()
    client.__enter__.return_value = client
    client.interactions.create.return_value = SimpleNamespace(output_text=response_text)
    monkeypatch.setattr(gemini.genai, "Client", MagicMock(return_value=client))
    return client


def test_gemini_generation_uses_structured_json(monkeypatch: pytest.MonkeyPatch) -> None:
    client = mock_gemini_client(monkeypatch, '{"sql":"SELECT 1"}')
    provider = gemini.GeminiProvider(model_name="test-model", api_key="test-key")

    sql = provider.generate_sql("count items", "items: id", "postgres")

    assert sql == "SELECT 1"
    client.interactions.create.assert_called_once()
    call = client.interactions.create.call_args.kwargs
    assert call["model"] == "test-model"
    assert call["response_format"]["mime_type"] == "application/json"
    assert call["response_format"]["schema"] == gemini.SQL_RESPONSE_SCHEMA


def test_gemini_preserves_candidates_for_downstream_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    client = mock_gemini_client(monkeypatch, '{"sql":["SELECT 1","SELECT 2","DELETE FROM items","SELECT 3","SELECT 4"]}')
    provider = gemini.GeminiProvider(model_name="test-model", api_key="test-key")

    candidates = provider.generate_candidates("count items", "items: id", "postgres")

    assert candidates == ["SELECT 1", "SELECT 2", "DELETE FROM items", "SELECT 3", "SELECT 4"]
    call = client.interactions.create.call_args.kwargs
    assert call["response_format"]["schema"] == gemini.CANDIDATES_RESPONSE_SCHEMA
    assert "items: id" in call["input"]
    assert "count items" in call["input"]
    assert "result rows" not in call["input"]
    assert "same question" in call["input"]
    assert "Vary the valid query approach" in call["input"]
    assert "do not change the requested meaning" in call["input"]


@pytest.mark.parametrize(
    ("question", "schema", "sql", "prompt_terms"),
    [
        (
            "Show order and customer names",
            "orders: id, customer_id\ncustomers: id, name\nForeign keys: orders -> customers",
            "SELECT customers.name FROM orders JOIN customers ON orders.customer_id = customers.id",
            ("foreign-key relationships", "listed tables and columns"),
        ),
        (
            "What is total revenue by category?",
            "products: category, revenue",
            "SELECT category, SUM(revenue) FROM products GROUP BY category",
            ("aggregation", "grouping"),
        ),
        (
            "How many orders were placed in 2024?",
            "orders: ordered_on",
            "SELECT COUNT(*) FROM orders WHERE ordered_on >= '2024-01-01' AND ordered_on < '2025-01-01'",
            ("filters", "sqlite syntax"),
        ),
    ],
)
def test_generation_prompt_preserves_join_aggregation_and_date_intent(
    monkeypatch: pytest.MonkeyPatch, question: str, schema: str, sql: str, prompt_terms: tuple[str, ...]
) -> None:
    client = mock_gemini_client(monkeypatch, json.dumps({"sql": sql}))
    provider = gemini.GeminiProvider(model_name="test-model", api_key="test-key")

    assert provider.generate_sql(question, schema, "sqlite") == sql
    prompt = client.interactions.create.call_args.kwargs["input"].casefold()
    assert question.casefold() in prompt
    assert json.dumps(schema, ensure_ascii=False).casefold() in prompt
    assert all(term in prompt for term in prompt_terms)


def test_repair_prompt_includes_question_schema_and_sanitized_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    sql = "SELECT name FROM customers WHERE active = 1"
    client = mock_gemini_client(monkeypatch, json.dumps({"sql": sql}))
    provider = gemini.GeminiProvider(model_name="test-model", api_key="test-key")

    repaired = provider.repair_sql(
        "List active customers",
        "customers: name, active",
        "postgres",
        "The database rejected a candidate query.",
    )

    prompt = client.interactions.create.call_args.kwargs["input"]
    assert repaired == sql
    assert "List active customers" in prompt
    assert "customers: name, active" in prompt
    assert "sanitized_failure_summary" in prompt
    assert "The database rejected a candidate query." in prompt


def test_gemini_retry_configuration_uses_sdk_http_options(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CANDORDB_GEMINI_TIMEOUT_MS", "45000")
    monkeypatch.setenv("CANDORDB_GEMINI_RETRY_ATTEMPTS", "3")
    monkeypatch.setenv("CANDORDB_GEMINI_RETRY_INITIAL_DELAY", "0.5")
    monkeypatch.setenv("CANDORDB_GEMINI_RETRY_MAX_DELAY", "4")
    mock_gemini_client(monkeypatch)

    gemini.GeminiProvider(api_key="test-key")

    http_options = gemini.genai.Client.call_args.kwargs["http_options"]
    retry_options = http_options.retry_options
    assert http_options.timeout == 45000
    assert retry_options.attempts == 3
    assert retry_options.initial_delay == 0.5
    assert retry_options.max_delay == 4
    assert retry_options.exp_base == 2
    assert retry_options.jitter == 1
    assert 408 in retry_options.http_status_codes
    assert 429 in retry_options.http_status_codes
    assert 503 in retry_options.http_status_codes
    assert 400 not in retry_options.http_status_codes
    assert 401 not in retry_options.http_status_codes


def test_gemini_retry_configuration_is_bounded_and_validated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CANDORDB_GEMINI_RETRY_ATTEMPTS", "6")
    mock_gemini_client(monkeypatch)

    with pytest.raises(ProviderConfigurationError, match="between 1 and 5"):
        gemini.GeminiProvider(api_key="test-key")


@pytest.mark.parametrize(
    ("error", "error_type", "message"),
    [
        (TimeoutError("timeout"), TransientGenerationError, "timed out"),
        (type("RateLimit", (Exception,), {"code": 429})("rate"), TransientGenerationError, "rate limit"),
        (type("Unavailable", (Exception,), {"code": 503})("server"), TransientGenerationError, "temporarily unavailable"),
        (ConnectionError("offline"), TransientGenerationError, "connect to Gemini"),
        (type("Unauthorized", (Exception,), {"code": 401})("secret"), ProviderConfigurationError, "authentication failed"),
        (type("UnknownModel", (Exception,), {"code": 404})("secret"), ProviderConfigurationError, "model was not found"),
    ],
)
def test_gemini_errors_are_classified_safely(error, error_type, message) -> None:
    with pytest.raises(error_type, match=message) as captured:
        gemini.GeminiProvider._raise_request_error(error)
    assert "secret" not in str(captured.value)
    assert captured.value.__cause__ is error


def test_gemini_client_is_reused_and_closed_for_provider_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    client = MagicMock()
    client.interactions.create.side_effect = [
        SimpleNamespace(output_text='{"sql":"SELECT 1"}'),
        SimpleNamespace(output_text='{"sql":["SELECT 1","SELECT 2","SELECT 3","SELECT 4","SELECT 5"]}'),
    ]
    factory = MagicMock(return_value=client)
    monkeypatch.setattr(gemini.genai, "Client", factory)
    provider = gemini.GeminiProvider(api_key="test-key")

    assert provider.generate_sql("question", "items: id", "sqlite") == "SELECT 1"
    assert provider.generate_candidates("question", "items: id", "sqlite") == [
        "SELECT 1", "SELECT 2", "SELECT 3", "SELECT 4", "SELECT 5"
    ]
    provider.close()
    provider.close()

    factory.assert_called_once()
    assert client.interactions.create.call_count == 2
    client.close.assert_called_once()


def test_configuration_loading_preserves_exported_values(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    application = tmp_path / "application.env"
    checkout = tmp_path / "checkout.env"
    application.write_text("GEMINI_MODEL=from-app\nCANDORDB_GEMINI_TIMEOUT_MS=45000\n", encoding="utf-8")
    checkout.write_text("GEMINI_MODEL=from-checkout\n", encoding="utf-8")
    monkeypatch.setattr(configuration, "configuration_paths", lambda: (application, checkout))
    monkeypatch.setenv("GEMINI_MODEL", "from-shell")

    configuration.load_configuration()

    assert os.environ["GEMINI_MODEL"] == "from-shell"
    assert os.environ["CANDORDB_GEMINI_TIMEOUT_MS"] == "45000"


def test_gemini_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with pytest.raises(ProviderConfigurationError, match="GEMINI_API_KEY is required"):
        get_generator()


def test_invalid_gemini_response_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_gemini_client(monkeypatch, "not json")
    provider = gemini.GeminiProvider(api_key="test-key")

    with pytest.raises(GenerationError, match="malformed JSON"):
        provider.generate_sql("question", "items: id", "postgres")


def test_empty_sql_response_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_gemini_client(monkeypatch, '{"sql":"  "}')
    provider = gemini.GeminiProvider(api_key="test-key")

    with pytest.raises(GenerationError, match="empty SQL"):
        provider.generate_sql("question", "items: id", "postgres")


def test_gemini_timeout_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    client = mock_gemini_client(monkeypatch)
    client.interactions.create.side_effect = TimeoutError
    provider = gemini.GeminiProvider(api_key="test-key")

    with pytest.raises(GenerationError, match="timed out"):
        provider.generate_sql("question", "items: id", "postgres")


def test_gemini_rate_limit_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    class RateLimitError(Exception):
        code = 429

    client = mock_gemini_client(monkeypatch)
    client.interactions.create.side_effect = RateLimitError
    provider = gemini.GeminiProvider(api_key="test-key")

    with pytest.raises(GenerationError, match="rate limit"):
        provider.generate_sql("question", "items: id", "postgres")


def test_unknown_provider_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    with pytest.raises(ProviderConfigurationError, match="Unsupported AI_PROVIDER: unknown"):
        get_generator(provider_name="unknown")


def test_factory_selects_gemini_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    provider = get_generator(model_name="override-model")

    assert isinstance(provider, gemini.GeminiProvider)
    assert provider.model_name == "override-model"


def test_generated_invalid_sql_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_gemini_client(monkeypatch, '{"sql":"DELETE FROM items"}')
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    with pytest.raises(GenerationError, match="invalid SQL"):
        generate_sql("question", "items: id", "postgres")


def create_test_engine():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE items (name TEXT NOT NULL)")
        connection.exec_driver_sql("INSERT INTO items (name) VALUES ('alpha')")
    with engine.connect() as connection:
        connection.exec_driver_sql("PRAGMA query_only = ON")

    @event.listens_for(engine, "before_cursor_execute", retval=True)
    def handle_postgres_settings(connection, cursor, statement, parameters, context, executemany):
        if statement.startswith("SET "):
            return "SELECT 1", ()
        return statement, parameters

    return engine


class DummyGenerator:
    def close(self) -> None:
        pass


def test_ask_executes_generated_sql_through_restricted_executor(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    engine = create_test_engine()
    monkeypatch.setattr(main, "get_schema_context", lambda question: "items: name")
    monkeypatch.setattr(main, "get_generator", lambda: DummyGenerator())
    monkeypatch.setattr(main, "generate_candidates", lambda question, schema, dialect, count, generator=None: ["SELECT name FROM items"] * count)
    monkeypatch.setattr(main, "repair_sql", lambda question, schema, dialect, error_summary="", generator=None: "SELECT name FROM items")
    monkeypatch.setattr(main, "get_database_url", lambda: "sqlite-test")
    monkeypatch.setattr(main, "get_database_engine", lambda database_url: engine)
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{(tmp_path / 'history.sqlite3').as_posix()}")

    response = main.ask(main.AskRequest(question="list items"))

    assert response["sql"] == "SELECT name FROM items"
    assert response["columns"] == ["name"]
    assert response["rows"] == [{"name": "alpha"}]
    assert response["truncated"] is False
    assert response["status"] == "warning"
    assert response["candidate_count"] == 1
    assert response["attempted_count"] == 1
    assert response["candidate_diagnostics"][0]["candidate_id"] == response["features"][0]["candidate_id"]
    engine.dispose()


def test_ask_explains_tied_result_groups_and_keeps_candidate_details(monkeypatch: pytest.MonkeyPatch, tmp_path) -> None:
    sql_statements = [f"SELECT {index} AS value" for index in range(1, 6)]
    row_values = {sql: value for sql, value in zip(sql_statements, [1, 1, 2, 2, 3], strict=True)}
    monkeypatch.setattr(main, "get_schema_context", lambda question: "products: id, product_name")
    monkeypatch.setattr(main, "get_generator", lambda: DummyGenerator())
    monkeypatch.setattr(main, "generate_candidates", lambda question, schema, dialect, count, generator=None: sql_statements)
    monkeypatch.setattr(
        main,
        "execute_query",
        lambda sql: {"columns": ["value"], "rows": [{"value": row_values[sql]}], "truncated": False},
    )
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{(tmp_path / 'tie-history.sqlite3').as_posix()}")

    response = main.ask(main.AskRequest(question="Which product generated the highest total sales revenue?"))

    assert response["status"] == "abstain"
    assert response["agreement"] == 0.4
    assert response["abstention_reason"] == "The largest result groups tied."
    assert response["candidate_count"] == response["attempted_count"] == 5
    assert [candidate["group_size"] for candidate in response["candidate_diagnostics"]] == [2, 2, 2, 2, 1]
    assert [candidate["candidate_id"] for candidate in response["candidate_diagnostics"]] == [
        feature["candidate_id"] for feature in response["features"]
    ]


def test_evaluation_uses_configured_provider_and_model_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path
) -> None:
    database_path = tmp_path / "sample.sqlite"
    engine = create_engine(f"sqlite+pysqlite:///{database_path}")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE items (name TEXT NOT NULL)")
        connection.exec_driver_sql("INSERT INTO items (name) VALUES ('alpha'), ('alpha')")
    engine.dispose()
    dataset_path = tmp_path / "questions.jsonl"
    dataset_path.write_text(
        '{"question":"count items","database":"sample.sqlite",'
        '"gold_sql":"SELECT name FROM items"}\n',
        encoding="utf-8",
    )
    calls = []

    def fake_generate_sql(question, schema, dialect, model=None, provider=None):
        calls.append((question, dialect, model, provider))
        return "SELECT name FROM items"

    monkeypatch.setenv("AI_PROVIDER", "gemini")
    monkeypatch.setattr(evaluation, "generate_sql", fake_generate_sql)
    output_path = tmp_path / "results.jsonl"

    summary = evaluation.evaluate_dataset(dataset_path, output_path, model="experiment-model")

    assert calls == [("count items", "sqlite", "experiment-model", None)]
    assert summary == {"questions": 1, "correct": 1, "execution_accuracy": 1.0}
    assert '"correct": true' in output_path.read_text(encoding="utf-8")


def test_generation_uses_configured_provider_without_legacy_import(monkeypatch: pytest.MonkeyPatch) -> None:
    mock_gemini_client(monkeypatch, '{"sql":"SELECT 1"}')
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setitem(sys.modules, "legacy_generation_client", None)

    assert generate_sql("question", "items: id", "postgres") == "SELECT 1"
