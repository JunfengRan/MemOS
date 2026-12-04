"""Compare the candidate catalog to PostgreSQL's interpretation of the reviewed DDL."""

import os

from pathlib import Path

import pytest

from storage_fixtures import LAB_ENABLED, connect, require_dsn, rows


pytestmark = LAB_ENABLED
TABLES = ("spaces", "topics", "project_entries", "messages", "episodes", "add_jobs")
EXPECTED = "review_reference"
ACTUAL = "project_memory"


@pytest.fixture(scope="module")
def catalog():
    ddl = Path(os.environ["PROMEM_ADD_LAB_REFERENCE_DDL"]).read_text()
    conn = connect(require_dsn(os.getenv("PROMEM_ADD_LAB_DSN")))
    try:
        with conn.cursor() as cur:
            # The runner supplies the reviewed DDL for this isolated database. The whole
            # reference schema is transactional and discarded when the connection closes.
            cur.execute(ddl)
        yield conn
    finally:
        conn.close()


def describe(catalog, query, schema, table):
    results = rows(catalog, query, (schema, table))
    return {
        tuple(value.replace(f"{schema}.", "") if isinstance(value, str) else value for value in row)
        for row in results
    }


def compare(catalog, query, table, *, allow_extra=False):
    expected = describe(catalog, query, EXPECTED, table)
    actual = describe(catalog, query, ACTUAL, table)
    assert expected, f"The reviewed DDL did not define {table} for {query.strip().splitlines()[0]}"
    assert expected <= actual, f"{table} missing or incompatible: {expected - actual!r}"
    if not allow_extra:
        assert actual <= expected, f"{table} has obsolete definitions: {actual - expected!r}"


@pytest.mark.parametrize("table", TABLES)
def test_reviewed_columns(catalog, table):
    compare(
        catalog,
        """
        SELECT a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull,
               a.attgenerated, pg_get_expr(d.adbin, d.adrelid)
        FROM pg_attribute a
        JOIN pg_class c ON c.oid = a.attrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
        WHERE n.nspname = %s AND c.relname = %s AND a.attnum > 0 AND NOT a.attisdropped
    """,
        table,
    )


@pytest.mark.parametrize("table", TABLES)
def test_reviewed_index_keys_and_predicates(catalog, table):
    compare(
        catalog,
        """
        SELECT i.indisunique, substring(pg_get_indexdef(i.indexrelid) FROM ' USING (.*)')
        FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relname = %s AND i.indisvalid
    """,
        table,
        allow_extra=True,
    )


@pytest.mark.parametrize("table", TABLES)
def test_reviewed_constraints(catalog, table):
    compare(
        catalog,
        """
        SELECT x.contype, pg_get_constraintdef(x.oid)
        FROM pg_constraint x JOIN pg_class c ON c.oid = x.conrelid
        JOIN pg_namespace n ON n.oid = c.relnamespace
        WHERE n.nspname = %s AND c.relname = %s AND x.convalidated
    """,
        table,
        allow_extra=True,
    )


def test_obsolete_live_tables_are_absent(catalog):
    assert rows(
        catalog,
        """
        SELECT to_regclass('project_memory.domains') IS NULL,
               to_regclass('project_memory.message_chunks') IS NULL,
               to_regclass('project_memory.turns') IS NULL,
               to_regclass('project_memory.add_episode_events') IS NULL
    """,
    ) == [(True, True, True, True)]
