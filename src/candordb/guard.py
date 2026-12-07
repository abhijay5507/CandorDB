from sqlglot import exp, parse
from sqlglot.errors import SqlglotError

BLOCKED_FUNCTIONS = {
    "PG_ADVISORY_LOCK",
    "PG_ADVISORY_LOCK_SHARED",
    "PG_ADVISORY_XACT_LOCK",
    "PG_ADVISORY_XACT_LOCK_SHARED",
    "PG_CANCEL_BACKEND",
    "PG_CREATE_LOGICAL_REPLICATION_SLOT",
    "PG_CREATE_PHYSICAL_REPLICATION_SLOT",
    "PG_CREATE_RESTORE_POINT",
    "PG_DROP_REPLICATION_SLOT",
    "PG_LOGICAL_EMIT_MESSAGE",
    "PG_NOTIFY",
    "PG_RELOAD_CONF",
    "PG_REPLICATION_ORIGIN_ADVANCE",
    "PG_ROTATE_LOGFILE",
    "PG_SLEEP",
    "PG_SLEEP_FOR",
    "PG_SLEEP_UNTIL",
    "PG_TERMINATE_BACKEND",
    "SET_CONFIG",
    "NEXTVAL",
    "SETVAL",
    "LO_EXPORT",
    "LO_IMPORT",
}
FORBIDDEN_EXPRESSIONS = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop, exp.Command)


def validate_select(sql: str, dialect: str, allowed_schema: str | None = None) -> None:
    try:
        statements = parse(sql, read=dialect)
    except SqlglotError as exc:
        raise ValueError("Invalid SQL") from exc

    if len(statements) != 1 or not isinstance(statements[0], exp.Select):
        raise ValueError("Only one SELECT statement is allowed")

    statement = statements[0]
    if statement.args.get("into") or statement.args.get("locks"):
        raise ValueError("SELECT INTO and row locks are not allowed")

    if any(isinstance(node, FORBIDDEN_EXPRESSIONS) for node in statement.walk()):
        raise ValueError("Only read-only SELECT queries are allowed")

    for table in statement.find_all(exp.Table):
        if table.db and allowed_schema and table.db.casefold() != allowed_schema.casefold():
            raise ValueError(f"Only tables in the {allowed_schema} schema are allowed")

    for function in statement.find_all(exp.Func):
        names = {function.sql_name().upper(), function.name.upper()}
        if names & BLOCKED_FUNCTIONS:
            raise ValueError("Query uses a restricted function")
