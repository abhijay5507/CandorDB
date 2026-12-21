import json
import os
from typing import Any

from fastapi import HTTPException

from candordb import history
from candordb.main import AskRequest, ask, get_database_url, health


def print_help() -> None:
    print("Enter a question in plain English, or use one of these commands:")
    print("  :history  Show recent questions")
    print("  :clear    Clear local question history")
    print("  :help     Show this help")
    print("  :quit     Exit CandorDB")


def print_result(response: dict[str, Any]) -> None:
    if response["status"] == "abstain":
        print("\nVerification label: ABSTAIN")
        print(response.get("abstention_reason") or "CandorDB could not select a result.")
    else:
        print("\nVerification label: UNVERIFIED")
        print(response.get("notice") or "Review the SQL and result yourself.")

    print(f"Agreement among executable candidates: {response['agreement']:.0%}")
    if response.get("attempted_count") is not None:
        print(f"Executable candidates: {response['candidate_count']} of {response['attempted_count']} attempted")
    if response.get("confidence") is not None:
        print(f"Verifier estimate: {response['confidence']:.0%} ({response.get('verifier_model') or 'trained model'})")
        print("This estimate is benchmark-trained and has not been calibrated for your database.")
    if response.get("sql"):
        print("\nSQL:")
        print(response["sql"])

    rows = response.get("rows", [])
    if rows:
        print("\nResult:")
        print(json.dumps(rows, indent=2, ensure_ascii=False, default=str))
        if response.get("truncated"):
            print("Only the first 100 rows are shown.")
    elif response["status"] != "abstain":
        print("\nThe query returned no rows.")

    if response["status"] == "abstain" and response.get("candidate_diagnostics"):
        show_candidate_diagnostics(response["candidate_diagnostics"])

    if response.get("interaction_id"):
        save_feedback(response["interaction_id"], response.get("selected_candidate_id"))


def show_candidate_diagnostics(candidates: list[dict[str, Any]]) -> None:
    answer = input("Show candidate SQL and result details locally? [y/N]: ").strip().casefold()
    if answer not in {"y", "yes"}:
        return
    for candidate in candidates:
        print(f"\n{candidate['candidate_id']}: " + ("executed" if candidate["success"] else f"failed during {candidate['stage']} ({candidate['error']})"))
        if candidate.get("group"):
            print(f"Result group: {candidate['group']} ({candidate['group_size']} candidate(s))")
        print("SQL:")
        print(candidate["sql"])
        result = candidate.get("result")
        if result:
            print("Columns:")
            print(json.dumps(result["columns"], ensure_ascii=False))
            print("Rows:")
            print(json.dumps(result["rows"], indent=2, ensure_ascii=False, default=str))
            if result.get("truncated"):
                print("Only the first 100 rows are shown.")


def save_feedback(interaction_id: int, candidate_id: str | None = None) -> None:
    answer = input("Label this result [correct/incorrect/unsure/enter to skip]: ").strip().casefold()
    if answer not in {"correct", "incorrect", "unsure"}:
        return
    history.save_feedback(interaction_id, answer, confirmed=answer != "unsure", candidate_id=candidate_id)
    if candidate_id is None:
        print("Feedback saved locally. No executed candidate was selected, so it is excluded from verifier training.")
    else:
        print(f"Feedback saved locally for {candidate_id}. It is not added to model training automatically.")


def print_history() -> None:
    records = history.list_history(20)
    if not records:
        print("No saved questions.")
        return
    for record in records:
        print(f"{record['id']}: [{record['status']}] {record['question']}")


def handle_question(question: str) -> None:
    try:
        response = ask(AskRequest(question=question))
    except HTTPException as exc:
        print(f"CandorDB: {exc.detail}")
        return
    except Exception as exc:
        print(f"CandorDB could not complete the request: {exc}")
        return
    print_result(response)


def main() -> None:
    print("CandorDB terminal prototype")
    print("Questions and retrieved schema are sent to Gemini. Query results stay on this computer.")
    try:
        get_database_url()
        health()
    except HTTPException as exc:
        print(f"Database setup problem: {exc.detail}")
        print("Check DATABASE_URL in your .env file and make sure PostgreSQL is running.")
        return

    if not os.getenv("GEMINI_API_KEY", "").strip():
        print("GEMINI_API_KEY is missing. Add your Gemini API key to .env and start CandorDB again.")
        return

    print("Connected to PostgreSQL. Type :help for commands or :quit to exit.")
    while True:
        try:
            question = input("\nCandorDB> ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            return

        if not question:
            continue
        if question in {":quit", ":q", ":exit"}:
            print("Goodbye.")
            return
        if question == ":help":
            print_help()
        elif question == ":history":
            print_history()
        elif question == ":clear":
            history.clear_history()
            print("Local question history cleared.")
        elif question.startswith(":"):
            print("Unknown command. Type :help to see available commands.")
        else:
            handle_question(question)


if __name__ == "__main__":
    main()
