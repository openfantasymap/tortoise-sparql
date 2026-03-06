"""
Tests for the SQL-to-SPARQL translator.

These tests do not require a running SPARQL endpoint.
"""

from __future__ import annotations

import datetime
import decimal

import pytest

from tortoise_sparql.translator import SqlToSparqlTranslator
from tortoise_sparql.exceptions import SparqlTranslationError
from tortoise_sparql.utils import (
    to_rdf_literal,
    to_sparql_filter_literal,
    from_rdf_binding,
)


# ---------------------------------------------------------------------------
# Utility function tests
# ---------------------------------------------------------------------------

class TestToRdfLiteral:
    def test_int(self):
        assert to_rdf_literal(42) == '"42"^^<http://www.w3.org/2001/XMLSchema#integer>'

    def test_float(self):
        assert to_rdf_literal(3.14) == '"3.14"^^<http://www.w3.org/2001/XMLSchema#double>'

    def test_bool_true(self):
        assert '"true"' in to_rdf_literal(True)

    def test_bool_false(self):
        assert '"false"' in to_rdf_literal(False)

    def test_string(self):
        assert to_rdf_literal("hello") == '"hello"'

    def test_string_escaping(self):
        result = to_rdf_literal('say "hi"')
        assert '\\"hi\\"' in result

    def test_decimal(self):
        result = to_rdf_literal(decimal.Decimal("9.99"))
        assert "decimal" in result
        assert "9.99" in result

    def test_datetime(self):
        dt = datetime.datetime(2024, 1, 15, 12, 0, 0)
        result = to_rdf_literal(dt)
        assert "dateTime" in result
        assert "2024-01-15" in result

    def test_date(self):
        d = datetime.date(2024, 6, 1)
        result = to_rdf_literal(d)
        assert "date" in result
        assert "2024-06-01" in result

    def test_none(self):
        assert to_rdf_literal(None) == '""'


class TestToSparqlFilterLiteral:
    def test_int_is_bare(self):
        assert to_sparql_filter_literal(42) == "42"

    def test_float_is_bare(self):
        assert to_sparql_filter_literal(3.14) == "3.14"

    def test_bool_true(self):
        assert to_sparql_filter_literal(True) == "true"

    def test_string(self):
        assert to_sparql_filter_literal("John") == '"John"'

    def test_string_with_quotes(self):
        result = to_sparql_filter_literal('say "hi"')
        assert '\\"hi\\"' in result


class TestFromRdfBinding:
    def test_integer(self):
        b = {"type": "literal", "value": "42", "datatype": "http://www.w3.org/2001/XMLSchema#integer"}
        assert from_rdf_binding(b) == 42

    def test_float(self):
        b = {"type": "literal", "value": "3.14", "datatype": "http://www.w3.org/2001/XMLSchema#double"}
        assert from_rdf_binding(b) == pytest.approx(3.14)

    def test_boolean_true(self):
        b = {"type": "literal", "value": "true", "datatype": "http://www.w3.org/2001/XMLSchema#boolean"}
        assert from_rdf_binding(b) is True

    def test_boolean_false(self):
        b = {"type": "literal", "value": "false", "datatype": "http://www.w3.org/2001/XMLSchema#boolean"}
        assert from_rdf_binding(b) is False

    def test_plain_string(self):
        b = {"type": "literal", "value": "hello"}
        assert from_rdf_binding(b) == "hello"

    def test_uri_extracts_local_name(self):
        b = {"type": "uri", "value": "http://example.org/author/42"}
        assert from_rdf_binding(b) == "42"

    def test_none(self):
        assert from_rdf_binding(None) is None

    def test_empty(self):
        assert from_rdf_binding({}) is None


# ---------------------------------------------------------------------------
# Translator: URI builders
# ---------------------------------------------------------------------------

class TestUriBuilders:
    def test_class_uri(self, translator):
        assert translator.class_uri("author") == "http://test.example.org/author"

    def test_instance_uri(self, translator):
        assert translator.instance_uri("author", 42) == "http://test.example.org/author/42"

    def test_pred_uri(self, translator):
        assert translator.pred_uri("author", "name") == "http://test.example.org/author#name"


# ---------------------------------------------------------------------------
# Translator: SELECT
# ---------------------------------------------------------------------------

class TestTranslateSelect:
    def test_simple_select(self, translator):
        sql = 'SELECT "author"."id","author"."name","author"."email" FROM "author"'
        sparql, cols = translator.translate_select(sql, [])

        assert cols == ["id", "name", "email"]
        assert "SELECT ?id ?name ?email" in sparql
        assert "a <http://test.example.org/author>" in sparql
        assert "author#id" in sparql
        assert "author#name" in sparql
        assert "OPTIONAL" in sparql

    def test_select_with_eq_filter(self, translator):
        sql = 'SELECT "author"."id","author"."name" FROM "author" WHERE "author"."name"=$1'
        sparql, cols = translator.translate_select(sql, ["John"])

        assert 'FILTER(?name = "John")' in sparql

    def test_select_with_gt_filter(self, translator):
        sql = 'SELECT "author"."id","author"."age" FROM "author" WHERE "author"."age">$1'
        sparql, cols = translator.translate_select(sql, [18])

        assert "FILTER(?age > 18)" in sparql

    def test_select_with_lt_filter(self, translator):
        sql = 'SELECT "author"."id" FROM "author" WHERE "author"."age"<$1'
        sparql, _ = translator.translate_select(sql, [65])
        assert "FILTER(?age < 65)" in sparql

    def test_select_with_and_filters(self, translator):
        sql = (
            'SELECT "author"."id" FROM "author" '
            'WHERE "author"."name"=$1 AND "author"."age">$2'
        )
        sparql, _ = translator.translate_select(sql, ["Ada", 30])
        assert 'FILTER(?name = "Ada")' in sparql
        assert "FILTER(?age > 30)" in sparql

    def test_select_with_or_filters(self, translator):
        sql = (
            'SELECT "author"."id" FROM "author" '
            'WHERE "author"."name"=$1 OR "author"."name"=$2'
        )
        sparql, _ = translator.translate_select(sql, ["Ada", "Bob"])
        # OR conditions should be merged into a single FILTER
        assert "||" in sparql

    def test_select_with_isnull_filter(self, translator):
        sql = 'SELECT "author"."id" FROM "author" WHERE "author"."email" IS NULL'
        sparql, _ = translator.translate_select(sql, [])
        assert "!bound(?email)" in sparql

    def test_select_with_is_not_null(self, translator):
        sql = 'SELECT "author"."id" FROM "author" WHERE "author"."email" IS NOT NULL'
        sparql, _ = translator.translate_select(sql, [])
        assert "bound(?email)" in sparql

    def test_select_with_like_contains(self, translator):
        sql = 'SELECT "author"."id" FROM "author" WHERE "author"."name" LIKE $1'
        sparql, _ = translator.translate_select(sql, ["%John%"])
        assert 'CONTAINS(STR(?name), "John")' in sparql

    def test_select_with_like_startswith(self, translator):
        sql = 'SELECT "author"."id" FROM "author" WHERE "author"."name" LIKE $1'
        sparql, _ = translator.translate_select(sql, ["Ada%"])
        assert 'STRSTARTS(STR(?name), "Ada")' in sparql

    def test_select_with_like_endswith(self, translator):
        sql = 'SELECT "author"."id" FROM "author" WHERE "author"."name" LIKE $1'
        sparql, _ = translator.translate_select(sql, ["%Lovelace"])
        assert 'STRENDS(STR(?name), "Lovelace")' in sparql

    def test_select_with_in_filter(self, translator):
        sql = 'SELECT "author"."id" FROM "author" WHERE "author"."id" IN ($1,$2,$3)'
        sparql, _ = translator.translate_select(sql, [1, 2, 3])
        # pypika emits $1,$2,$3 without spaces; after substitution: 1,2,3
        assert "?id IN (1,2,3)" in sparql

    def test_select_with_limit(self, translator):
        sql = 'SELECT "author"."id" FROM "author" LIMIT 10'
        sparql, _ = translator.translate_select(sql, [])
        assert "LIMIT 10" in sparql

    def test_select_with_offset(self, translator):
        sql = 'SELECT "author"."id" FROM "author" LIMIT 10 OFFSET 5'
        sparql, _ = translator.translate_select(sql, [])
        assert "OFFSET 5" in sparql

    def test_select_with_order_by_asc(self, translator):
        sql = 'SELECT "author"."id" FROM "author" ORDER BY "author"."name" ASC'
        sparql, _ = translator.translate_select(sql, [])
        assert "ORDER BY ASC(?name)" in sparql

    def test_select_with_order_by_desc(self, translator):
        sql = 'SELECT "author"."id" FROM "author" ORDER BY "author"."id" DESC'
        sparql, _ = translator.translate_select(sql, [])
        assert "ORDER BY DESC(?id)" in sparql


# ---------------------------------------------------------------------------
# Translator: COUNT
# ---------------------------------------------------------------------------

class TestTranslateCount:
    def test_basic_count(self, translator):
        sql = 'SELECT COUNT("author"."id") "count" FROM "author"'
        sparql = translator.translate_count(sql, [])
        assert "COUNT" in sparql
        assert "author" in sparql

    def test_count_with_filter(self, translator):
        sql = 'SELECT COUNT("author"."id") "count" FROM "author" WHERE "author"."name"=$1'
        sparql = translator.translate_count(sql, ["Ada"])
        assert 'FILTER(?name = "Ada")' in sparql


# ---------------------------------------------------------------------------
# Translator: EXISTS
# ---------------------------------------------------------------------------

class TestTranslateExists:
    def test_basic_exists(self, translator):
        sql = 'SELECT 1 FROM "author" LIMIT 1'
        sparql = translator.translate_exists(sql, [])
        assert "LIMIT 1" in sparql
        assert "author" in sparql

    def test_exists_with_filter(self, translator):
        sql = 'SELECT 1 FROM "author" WHERE "author"."name"=$1 LIMIT 1'
        sparql = translator.translate_exists(sql, ["Ada"])
        assert 'FILTER(?name = "Ada")' in sparql


# ---------------------------------------------------------------------------
# Translator: INSERT
# ---------------------------------------------------------------------------

class TestTranslateInsert:
    def test_simple_insert(self, translator):
        sql = 'INSERT INTO "author" ("id","name","email") VALUES ($1,$2,$3)'
        sparql, pk_val = translator.translate_insert(sql, [1, "Ada", "ada@example.org"])

        assert pk_val == 1
        assert "INSERT DATA" in sparql
        assert "http://test.example.org/author/1" in sparql
        assert '"Ada"' in sparql
        assert "ada@example.org" in sparql

    def test_insert_without_pk_returns_none_pk(self, translator):
        sql = 'INSERT INTO "author" ("name","email") VALUES ($1,$2)'
        sparql, pk_val = translator.translate_insert(sql, ["Bob", "bob@example.org"])

        assert pk_val is None  # No id column in SQL
        assert "INSERT DATA" in sparql

    def test_insert_adds_rdf_type(self, translator):
        sql = 'INSERT INTO "author" ("id","name") VALUES ($1,$2)'
        sparql, _ = translator.translate_insert(sql, [5, "Test"])
        assert "a <http://test.example.org/author>" in sparql

    def test_insert_null_value_omitted(self, translator):
        sql = 'INSERT INTO "author" ("id","name","email") VALUES ($1,$2,$3)'
        sparql, _ = translator.translate_insert(sql, [1, "Test", None])
        # NULL email should not appear as a triple
        assert "author#email" not in sparql


# ---------------------------------------------------------------------------
# Translator: UPDATE
# ---------------------------------------------------------------------------

class TestTranslateUpdate:
    def test_simple_update(self, translator):
        sql = 'UPDATE "author" SET "name"=$1,"email"=$2 WHERE "author"."id"=$3'
        sparql = translator.translate_update(sql, ["Ada Lovelace", "ada@example.org", 42])

        assert "DELETE" in sparql
        assert "INSERT" in sparql
        assert "WHERE" in sparql
        assert "author/42" in sparql
        assert "Ada Lovelace" in sparql

    def test_update_uses_optional_in_where(self, translator):
        sql = 'UPDATE "author" SET "name"=$1 WHERE "author"."id"=$2'
        sparql = translator.translate_update(sql, ["New Name", 1])
        assert "OPTIONAL" in sparql

    def test_update_null_field_not_in_insert(self, translator):
        sql = 'UPDATE "author" SET "email"=$1 WHERE "author"."id"=$2'
        sparql = translator.translate_update(sql, [None, 1])
        # NULL value should not appear in the INSERT block
        assert "author#email" not in sparql.split("INSERT")[1].split("WHERE")[0]


# ---------------------------------------------------------------------------
# Translator: DELETE
# ---------------------------------------------------------------------------

class TestTranslateDelete:
    def test_pk_delete_uses_filter_path(self, translator):
        # translate_delete always uses the filter-based path.
        # Single-instance PK deletes bypass this via SparqlExecutor.execute_delete.
        sql = 'DELETE FROM "author" WHERE "author"."id"=$1'
        sparql = translator.translate_delete(sql, [42])
        assert "DELETE" in sparql
        assert "WHERE" in sparql
        assert "?id = 42" in sparql

    def test_bulk_filter_delete(self, translator):
        sql = 'DELETE FROM "author" WHERE "author"."name"=$1'
        sparql = translator.translate_delete(sql, ["Ada"])
        assert "DELETE" in sparql
        assert "WHERE" in sparql
        assert '?name = "Ada"' in sparql


# ---------------------------------------------------------------------------
# Translator: auto-detect (translate())
# ---------------------------------------------------------------------------

class TestTranslateAutoDetect:
    def test_detects_select(self, translator):
        sql = 'SELECT "author"."id" FROM "author"'
        qtype, _, _ = translator.translate(sql, [])
        assert qtype == "select"

    def test_detects_count(self, translator):
        sql = 'SELECT COUNT("author"."id") "count" FROM "author"'
        qtype, _, cols = translator.translate(sql, [])
        assert qtype == "count"
        assert cols == ["count"]

    def test_detects_exists(self, translator):
        sql = 'SELECT 1 FROM "author" LIMIT 1'
        qtype, _, _ = translator.translate(sql, [])
        assert qtype == "exists"

    def test_detects_insert(self, translator):
        sql = 'INSERT INTO "author" ("id","name") VALUES ($1,$2)'
        qtype, _, _ = translator.translate(sql, [1, "Ada"])
        assert qtype == "insert"

    def test_detects_update(self, translator):
        sql = 'UPDATE "author" SET "name"=$1 WHERE "author"."id"=$2'
        qtype, _, _ = translator.translate(sql, ["Ada", 1])
        assert qtype == "update"

    def test_detects_delete(self, translator):
        sql = 'DELETE FROM "author" WHERE "author"."id"=$1'
        qtype, _, _ = translator.translate(sql, [1])
        assert qtype == "delete"

    def test_unsupported_raises(self, translator):
        with pytest.raises(SparqlTranslationError):
            translator.translate("PRAGMA journal_mode=WAL", [])


# ---------------------------------------------------------------------------
# Translator: format_results
# ---------------------------------------------------------------------------

class TestFormatResults:
    def test_basic_formatting(self, translator):
        bindings = [
            {
                "id": {"type": "literal", "value": "1", "datatype": "http://www.w3.org/2001/XMLSchema#integer"},
                "name": {"type": "literal", "value": "Ada"},
            }
        ]
        rows = translator.format_results(bindings, ["id", "name"])
        assert rows == [{"id": 1, "name": "Ada"}]

    def test_missing_column_is_none(self, translator):
        bindings = [{"id": {"type": "literal", "value": "1", "datatype": "http://www.w3.org/2001/XMLSchema#integer"}}]
        rows = translator.format_results(bindings, ["id", "name"])
        assert rows[0]["name"] is None

    def test_empty_bindings(self, translator):
        rows = translator.format_results([], ["id", "name"])
        assert rows == []

    def test_multiple_rows(self, translator):
        bindings = [
            {"id": {"type": "literal", "value": "1", "datatype": "http://www.w3.org/2001/XMLSchema#integer"}},
            {"id": {"type": "literal", "value": "2", "datatype": "http://www.w3.org/2001/XMLSchema#integer"}},
        ]
        rows = translator.format_results(bindings, ["id"])
        assert [r["id"] for r in rows] == [1, 2]


# ---------------------------------------------------------------------------
# build_sparql_config helper
# ---------------------------------------------------------------------------

class TestBuildSparqlConfig:
    def test_basic_url(self):
        from tortoise_sparql import build_sparql_config

        cfg = build_sparql_config("sparql://localhost:3030/myds")
        assert cfg["host"] == "localhost"
        assert cfg["port"] == 3030
        assert cfg["database"] == "myds"

    def test_with_base_uri(self):
        from tortoise_sparql import build_sparql_config

        cfg = build_sparql_config(
            "sparql://localhost:3030/ds?base_uri=http://example.org/"
        )
        assert cfg["base_uri"] == "http://example.org/"

    def test_with_auth(self):
        from tortoise_sparql import build_sparql_config

        cfg = build_sparql_config("sparql://admin:secret@localhost:3030/ds")
        assert cfg["username"] == "admin"
        assert cfg["password"] == "secret"

    def test_invalid_scheme_raises(self):
        from tortoise_sparql import build_sparql_config

        with pytest.raises(ValueError, match="Unsupported URL scheme"):
            build_sparql_config("postgres://localhost/mydb")
