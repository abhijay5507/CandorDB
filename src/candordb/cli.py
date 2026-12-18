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
        print("No single result was supported by the candidate queries.")
    else:
        print("\nVerification label: UNVERIFIED")
        print("No trained verifier is available. Review the SQL and result yourself.")

    print(f"Agreement among executable candidates: {response['agreement']:.0%}")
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

    if response.get("interaction_id"):
        save_feedback(response["interaction_id"])


def save_feedback(interaction_id: int) -> None:
    answer = input("Label this result [correct/incorrect/unsure/enter to skip]: ").strip().casefold()
    if answer not in {"correct", "incorrect", "unsure"}:
        return
    history.save_feedback(interaction_id, answer, confirmed=answer != "unsure")
    print("Feedback saved locally. It does not train the verifier yet.")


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
