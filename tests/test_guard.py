import pytest
from pathlib import Path

from candordb.guard import validate_select

UNSAFE_QUERIES = [
    "INSERT INTO public.items VALUES (1)",
    "UPDATE public.items SET id = 1",
    "DELETE FROM public.items",
    "MERGE INTO public.items USING public.other_items ON items.id = other_items.id WHEN MATCHED THEN DELETE",
    "CREATE TABLE public.items (id INT)",
    "DROP TABLE public.items",
    "ALTER TABLE public.items ADD COLUMN name TEXT",
    "TRUNCATE TABLE public.items",
    "SELECT * INTO public.copy_items FROM public.items",
    "SELECT * FROM public.items FOR UPDATE",
    "SELECT * FROM public.items FOR SHARE",
    "SELECT 1; SELECT 2",
    "SELECT 1; DROP TABLE public.items",
    "WITH removed AS (DELETE FROM public.items RETURNING *) SELECT * FROM removed",
    "SELECT nextval('public.items_id_seq')",
    "SELECT setval('public.items_id_seq', 1)",
    "SELECT pg_sleep(10)",
    "SELECT pg_notify('channel', 'payload')",
    "SELECT set_config('search_path', 'public', false)",
    "SELECT * FROM private.items",
    "SELECT * FROM pg_catalog.pg_class",
    "COPY public.items TO '/tmp/items.csv'",
    "CALL public.update_items()",
    "DO $$ BEGIN DELETE FROM public.items; END $$",
    "GRANT SELECT ON public.items TO public",
    "SELECT lo_import('/tmp/input')",
    "SELECT pg_terminate_backend(1)",
]


@pytest.mark.parametrize("sql", UNSAFE_QUERIES)
def test_rejects_unsafe_queries(sql: str) -> None:
    with pytest.raises(ValueError):
        validate_select(sql, dialect="postgres", allowed_schema="public")


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 1",
        "SELECT id FROM public.items WHERE id > 1",
        "WITH selected AS (SELECT id FROM public.items) SELECT id FROM selected",
        "SELECT COUNT(*) FROM public.items",
    ],
)
def test_accepts_read_only_select_queries(sql: str) -> None:
    validate_select(sql, dialect="postgres", allowed_schema="public")


def test_compose_reader_role_has_no_write_grants() -> None:
    init_sql = Path("sql/init.sql").read_text(encoding="utf-8").casefold()

    assert "grant select on all tables in schema public to candordb_reader" in init_sql
    assert "grant insert" not in init_sql
    assert "grant update" not in init_sql
    assert "grant delete" not in init_sql
    assert "grant all" not in init_sql
