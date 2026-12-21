from candordb import history
from candordb import main
from candordb.main import app
from fastapi.testclient import TestClient


def test_history_retention_clear_and_feedback(tmp_path, monkeypatch) -> None:
    database_path = tmp_path / "history.sqlite3"
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{database_path.as_posix()}")
    interaction_id = history.save_interaction("count orders", {"status": "warning", "confidence": 0.5, "rows": []})

    history.save_feedback(interaction_id, "correct", confirmed=True)

    records = history.list_history()
    assert records[0]["question"] == "count orders"
    history.clear_history()
    assert history.list_history() == []


def test_local_history_feedback_and_ui_endpoints(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{(tmp_path / 'api-history.sqlite3').as_posix()}")
    interaction_id = history.save_interaction("show sales", {"status": "warning", "confidence": None, "rows": []})
    client = TestClient(app)
    feedback_response = client.post("/v1/feedback", json={"interaction_id": interaction_id, "label": "correct", "confirmed": True})
    history_response = client.get("/v1/history")
    page_response = client.get("/")
    clear_response = client.delete("/v1/history")

    assert feedback_response.status_code == 200
    assert feedback_response.json() == {"status": "saved", "confirmed": True}
    assert history_response.json()[0]["question"] == "show sales"
    assert "CandorDB" in page_response.text
    assert clear_response.status_code == 200
    assert history.list_history() == []


def test_candidate_feedback_requires_and_preserves_candidate_identity(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{(tmp_path / 'candidate-history.sqlite3').as_posix()}")
    response = {
        "status": "warning",
        "confidence": 0.7,
        "database_id": "schema-hash",
        "candidate_diagnostics": [{"candidate_id": "candidate-1", "success": True, "selected": True}],
        "features": [{"candidate_id": "candidate-1", "execution_success": 1.0, "group_agreement": 0.8}],
    }
    interaction_id = history.save_interaction("show sales", response)

    try:
        history.save_feedback(interaction_id, "correct", True, "candidate-2")
    except ValueError as exc:
        assert "executed candidate" in str(exc)
    else:
        raise AssertionError("Feedback accepted an unrelated candidate")

    history.save_feedback(interaction_id, "correct", True, "candidate-1")
    history.save_feedback(interaction_id, "unsure", True, "candidate-1")

    records = history.candidate_feedback_records()
    assert len(records) == 1
    assert records[0]["label"] == 1
    assert records[0]["label_source"] == "human_confirmed"
    assert records[0]["selected"] is True


def test_benchmark_verifier_score_does_not_promote_user_database_answer(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("METADATA_DATABASE_URL", f"sqlite:///{(tmp_path / 'runtime-history.sqlite3').as_posix()}")
    monkeypatch.setattr(main, "get_schema_context", lambda question: "products: id, name")
    monkeypatch.setattr(main, "generate_candidates", lambda *args, **kwargs: ["SELECT 1 AS value"])
    monkeypatch.setattr(main, "execute_query", lambda sql: {"columns": ["value"], "rows": [{"value": 1}], "truncated": False})
    monkeypatch.setattr(
        main,
        "load_artifact",
        lambda: {"model": type("Model", (), {"predict_proba": lambda self, matrix: [[0.2, 0.8]]})(), "model_family": "test-model"},
    )

    response = main.ask(main.AskRequest(question="How many products?"))

    assert response["status"] == "warning"
    assert response["confidence"] == 0.8
    assert response["verifier_model"] == "test-model"
    assert response["selected_candidate_id"] == "candidate-1"
    assert response["candidate_diagnostics"][0]["selected"] is True
