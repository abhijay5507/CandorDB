from candordb import history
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
