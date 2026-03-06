"""
Tests for the SparqlClient.

Uses aioresponses to mock the SPARQL HTTP endpoint — no running instance needed.
"""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from tortoise_sparql.client import SparqlClient
from tortoise_sparql.exceptions import SparqlConnectionError, SparqlQueryError


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def make_client(**kwargs) -> SparqlClient:
    defaults = {
        "connection_name": "default",
        "host": "localhost",
        "port": 3030,
        "database": "testds",
        "base_uri": "http://test.example.org/",
    }
    defaults.update(kwargs)
    return SparqlClient(**defaults)


def sparql_select_response(bindings: list[dict]) -> dict:
    """Build a minimal SPARQL JSON results envelope."""
    return {
        "results": {"bindings": bindings},
        "head": {"vars": list(bindings[0].keys()) if bindings else []},
    }


# ---------------------------------------------------------------------------
# Client construction
# ---------------------------------------------------------------------------

class TestClientInit:
    def test_default_endpoints(self):
        client = make_client()
        assert client.query_endpoint == "http://localhost:3030/testds/query"
        assert client.update_endpoint == "http://localhost:3030/testds/update"

    def test_custom_paths(self):
        client = make_client(query_path="/sparql", update_path="/sparql/update")
        assert client.query_endpoint.endswith("/sparql")
        assert client.update_endpoint.endswith("/sparql/update")

    def test_base_uri_normalisation(self):
        client = make_client(base_uri="http://example.org")
        assert client.base_uri == "http://example.org/"

    def test_client_class_exposed(self):
        import tortoise_sparql

        assert tortoise_sparql.client_class is SparqlClient

    def test_executor_class_wired(self):
        from tortoise_sparql.executor import SparqlExecutor

        client = make_client()
        assert client.executor_class is SparqlExecutor

    def test_schema_generator_wired(self):
        from tortoise_sparql.schema_generator import SparqlSchemaGenerator

        client = make_client()
        assert client.schema_generator is SparqlSchemaGenerator


# ---------------------------------------------------------------------------
# Connection lifecycle
# ---------------------------------------------------------------------------

class TestConnectionLifecycle:
    @pytest.mark.asyncio
    async def test_create_connection_creates_session(self):
        client = make_client()
        await client.create_connection(with_db=True)
        assert client._session is not None
        assert not client._session.closed
        await client.close()

    @pytest.mark.asyncio
    async def test_close_clears_session(self):
        client = make_client()
        await client.create_connection()
        await client.close()
        assert client._session is None

    @pytest.mark.asyncio
    async def test_execute_without_session_raises(self):
        client = make_client()
        with pytest.raises(SparqlConnectionError, match="No active SPARQL session"):
            await client._sparql_query("SELECT ?s WHERE { ?s ?p ?o }")


# ---------------------------------------------------------------------------
# execute_query — SELECT
# ---------------------------------------------------------------------------

class TestExecuteQuerySelect:
    @pytest.mark.asyncio
    async def test_select_returns_rows(self):
        client = make_client()
        bindings = [
            {
                "id": {"type": "literal", "value": "1", "datatype": "http://www.w3.org/2001/XMLSchema#integer"},
                "name": {"type": "literal", "value": "Ada"},
            }
        ]

        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value=sparql_select_response(bindings))
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        sql = 'SELECT "author"."id","author"."name" FROM "author"'
        count, rows = await client.execute_query(sql, [])

        assert count == 1
        assert rows[0]["id"] == 1
        assert rows[0]["name"] == "Ada"

    @pytest.mark.asyncio
    async def test_count_query_returns_count_row(self):
        client = make_client()
        bindings = [{"count": {"type": "literal", "value": "5", "datatype": "http://www.w3.org/2001/XMLSchema#integer"}}]

        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value=sparql_select_response(bindings))
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        sql = 'SELECT COUNT("author"."id") "count" FROM "author"'
        count, rows = await client.execute_query(sql, [])

        assert rows[0]["count"] == 5

    @pytest.mark.asyncio
    async def test_exists_returns_nonzero_rowcount(self):
        client = make_client()
        bindings = [{"_s": {"type": "uri", "value": "http://test.example.org/author/1"}}]

        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value=sparql_select_response(bindings))
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        sql = 'SELECT 1 FROM "author" WHERE "author"."name"=$1 LIMIT 1'
        rowcount, _ = await client.execute_query(sql, ["Ada"])
        assert rowcount == 1

    @pytest.mark.asyncio
    async def test_exists_returns_zero_when_empty(self):
        client = make_client()

        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value=sparql_select_response([]))
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        sql = 'SELECT 1 FROM "author" LIMIT 1'
        rowcount, _ = await client.execute_query(sql, [])
        assert rowcount == 0


# ---------------------------------------------------------------------------
# execute_query — DELETE / UPDATE
# ---------------------------------------------------------------------------

class TestExecuteQueryMutations:
    @pytest.mark.asyncio
    async def test_delete_calls_sparql_update(self):
        client = make_client()

        mock_resp = AsyncMock()
        mock_resp.status = 204
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.post = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        sql = 'DELETE FROM "author" WHERE "author"."id"=$1'
        rowcount, rows = await client.execute_query(sql, [1])
        assert rowcount == 1
        assert rows == []

        # Verify SPARQL update was called
        mock_session.post.assert_called_once()

    @pytest.mark.asyncio
    async def test_update_calls_sparql_update(self):
        client = make_client()

        mock_resp = AsyncMock()
        mock_resp.status = 204
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.post = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        sql = 'UPDATE "author" SET "name"=$1 WHERE "author"."id"=$2'
        rowcount, rows = await client.execute_query(sql, ["New Name", 1])
        assert rowcount == 1
        assert rows == []


# ---------------------------------------------------------------------------
# execute_script — DDL no-op
# ---------------------------------------------------------------------------

class TestExecuteScript:
    @pytest.mark.asyncio
    async def test_create_table_is_ignored(self):
        client = make_client()
        # Should not raise even without a session
        await client.execute_script('CREATE TABLE "author" ("id" INT)')

    @pytest.mark.asyncio
    async def test_empty_script_is_ignored(self):
        client = make_client()
        await client.execute_script("")


# ---------------------------------------------------------------------------
# HTTP error handling
# ---------------------------------------------------------------------------

class TestHttpErrorHandling:
    @pytest.mark.asyncio
    async def test_400_raises_sparql_query_error(self):
        client = make_client()

        mock_resp = AsyncMock()
        mock_resp.status = 400
        mock_resp.text = AsyncMock(return_value="Bad Request: malformed query")
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        with pytest.raises(SparqlQueryError, match="HTTP 400"):
            await client._sparql_query("INVALID SPARQL")

    @pytest.mark.asyncio
    async def test_500_raises_sparql_query_error(self):
        client = make_client()

        mock_resp = AsyncMock()
        mock_resp.status = 500
        mock_resp.text = AsyncMock(return_value="Internal Server Error")
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.post = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        with pytest.raises(SparqlQueryError, match="HTTP 500"):
            await client._sparql_update("DELETE WHERE { ?s ?p ?o }")


# ---------------------------------------------------------------------------
# _generate_pk
# ---------------------------------------------------------------------------

class TestGeneratePk:
    @pytest.mark.asyncio
    async def test_generates_next_integer(self):
        from tortoise.fields import IntField

        client = make_client()

        # Mock the max PK query response
        bindings = [
            {"max_pk": {"type": "literal", "value": "5", "datatype": "http://www.w3.org/2001/XMLSchema#integer"}}
        ]
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value=sparql_select_response(bindings))
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        pk_field = IntField()
        pk_field.generated = True
        next_pk = await client._generate_pk("author", "id", pk_field)
        assert next_pk == 6

    @pytest.mark.asyncio
    async def test_generates_1_when_empty(self):
        from tortoise.fields import IntField

        client = make_client()

        # No bindings — empty store
        mock_resp = AsyncMock()
        mock_resp.status = 200
        mock_resp.json = AsyncMock(return_value=sparql_select_response([]))
        mock_session = MagicMock()
        mock_session.closed = False
        mock_session.get = MagicMock(return_value=AsyncMock(__aenter__=AsyncMock(return_value=mock_resp), __aexit__=AsyncMock(return_value=False)))

        client._session = mock_session

        pk_field = IntField()
        pk_field.generated = True
        next_pk = await client._generate_pk("author", "id", pk_field)
        assert next_pk == 1

    @pytest.mark.asyncio
    async def test_uuid_field_returns_uuid_string(self):
        from tortoise.fields import UUIDField

        client = make_client()
        pk_field = UUIDField()
        pk_field.generated = True

        result = await client._generate_pk("author", "id", pk_field)
        import uuid
        # Should be a valid UUID string
        uuid.UUID(str(result))
