from fastapi.testclient import TestClient

from candordb import main


def test_root_serves_json_when_frontend_has_not_been_built(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(main, "FRONTEND_DIST", tmp_path / "missing-dist")

    response = TestClient(main.app).get("/")

    assert response.status_code == 200
    assert response.json() == {
        "application": "CandorDB",
        "interface": "terminal",
        "command": "candordb",
    }


def test_root_serves_built_frontend_index(tmp_path, monkeypatch) -> None:
    frontend_dist = tmp_path / "dist"
    frontend_dist.mkdir()
    (frontend_dist / "index.html").write_text("<html><title>CandorDB UI</title></html>", encoding="utf-8")
    monkeypatch.setattr(main, "FRONTEND_DIST", frontend_dist)

    response = TestClient(main.app).get("/")

    assert response.status_code == 200
    assert "CandorDB UI" in response.text
