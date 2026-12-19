import json

from candordb.cli import print_result


def test_abstention_explains_reason_and_prints_local_diagnostics_when_requested(monkeypatch, capsys) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    response = {
        "status": "abstain",
        "agreement": 0.4,
        "candidate_count": 5,
        "attempted_count": 5,
        "abstention_reason": "The largest result groups tied.",
        "candidate_diagnostics": [
            {
                "candidate_id": "candidate-1",
                "success": True,
                "stage": None,
                "error": None,
                "group": "abc123",
                "group_size": 2,
                "sql": "SELECT name FROM public.products",
                "result": {"columns": ["name"], "rows": [{"name": "Keyboard"}], "truncated": False},
            }
        ],
    }

    print_result(response)

    output = capsys.readouterr().out
    assert "The largest result groups tied." in output
    assert "candidate-1: executed" in output
    assert "SELECT name FROM public.products" in output
    assert json.dumps([{"name": "Keyboard"}], indent=2, ensure_ascii=False) in output


def test_abstention_hides_diagnostics_by_default(monkeypatch, capsys) -> None:
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    response = {
        "status": "abstain",
        "agreement": 0,
        "candidate_count": 0,
        "attempted_count": 1,
        "abstention_reason": "No candidate query executed successfully.",
        "candidate_diagnostics": [
            {"candidate_id": "candidate-1", "success": False, "stage": "execution", "error": "TimeoutError", "sql": "SELECT 1", "group": None, "group_size": 0, "result": None}
        ],
    }

    print_result(response)

    output = capsys.readouterr().out
    assert "No candidate query executed successfully." in output
    assert "candidate-1: failed" not in output
