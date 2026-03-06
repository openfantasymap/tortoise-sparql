"""
Tortoise ORM SPARQL backend — database client.

The ``SparqlClient`` connects to a SPARQL 1.1 HTTP endpoint (e.g. Apache Jena
Fuseki, Virtuoso, GraphDB) and translates Tortoise ORM's SQL queries into
equivalent SPARQL queries on the fly.

Connection parameters (passed via Tortoise ``credentials`` dict):

    host        SPARQL server hostname (default: "localhost")
    port        SPARQL server port     (default: 3030)
    database    Dataset/repository name (default: "ds")
    base_uri    Base URI for RDF resources (default: "http://tortoise.example.org/")
    graph_uri   Optional named graph URI (default: None — use the default graph)
    query_path  Path suffix for the SPARQL query endpoint (default: "/query")
    update_path Path suffix for the SPARQL update endpoint (default: "/update")
    username    Optional HTTP Basic Auth username
    password    Optional HTTP Basic Auth password
    timeout     Request timeout in seconds (default: 30)
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from contextlib import asynccontextmanager
from typing import Any

import aiohttp

from tortoise.backends.base.client import (
    BaseDBAsyncClient,
    Capabilities,
    ConnectionWrapper,
)

from .exceptions import SparqlConnectionError, SparqlQueryError
from .translator import SqlToSparqlTranslator

logger = logging.getLogger("tortoise.backends.sparql")


class SparqlClient(BaseDBAsyncClient):
    """
    Tortoise ORM async database client that communicates with a SPARQL 1.1
    HTTP endpoint.

    This class is discovered by Tortoise as the backend's ``client_class``
    when ``engine = "tortoise_sparql"`` is specified in the connection config.
    """

    # Tortoise uses these class attributes to discover the executor and schema
    # generator.  They are set after those classes are defined (see __init__.py).
    executor_class: type  # set in __init__.py
    schema_generator: type  # set in __init__.py

    capabilities = Capabilities(
        "sparql",
        daemon=True,
        requires_limit=False,
        inline_comment=False,
        support_for_update=False,
        support_update_limit_order_by=False,
        can_rollback_ddl=False,
    )

    def __init__(
        self,
        host: str = "localhost",
        port: int = 3030,
        database: str = "ds",
        base_uri: str = "http://tortoise.example.org/",
        graph_uri: str | None = None,
        query_path: str = "/query",
        update_path: str = "/update",
        username: str | None = None,
        password: str | None = None,
        timeout: int = 30,
        **kwargs: Any,
    ) -> None:
        super().__init__(**kwargs)

        self._host = host
        self._port = int(port)
        self._database = database

        # Build endpoint URLs
        _base = f"http://{host}:{port}/{database}"
        self.query_endpoint = _base + query_path
        self.update_endpoint = _base + update_path

        self.base_uri = base_uri.rstrip("/") + "/"
        self.graph_uri = graph_uri
        self._timeout = aiohttp.ClientTimeout(total=int(timeout))

        self._auth: aiohttp.BasicAuth | None = (
            aiohttp.BasicAuth(username, password or "") if username else None
        )

        self._session: aiohttp.ClientSession | None = None
        self.translator = SqlToSparqlTranslator(self.base_uri)

    # ------------------------------------------------------------------
    # Connection lifecycle
    # ------------------------------------------------------------------

    async def create_connection(self, with_db: bool = True) -> None:
        if self._session is None or self._session.closed:
            connector = aiohttp.TCPConnector(limit=20)
            self._session = aiohttp.ClientSession(
                connector=connector,
                timeout=self._timeout,
                auth=self._auth,
            )
        await self._post_connect()
        logger.debug(
            "SPARQL connection established: query=%s update=%s",
            self.query_endpoint,
            self.update_endpoint,
        )

    async def close(self) -> None:
        if self._session and not self._session.closed:
            await self._session.close()
            self._session = None
        logger.debug("SPARQL connection closed")

    async def db_create(self) -> None:
        """No-op: SPARQL datasets are created externally."""

    async def db_delete(self) -> None:
        """Attempt to clear all data in the configured graph/dataset."""
        try:
            if self.graph_uri:
                sparql = f"CLEAR GRAPH <{self.graph_uri}>"
            else:
                sparql = "CLEAR ALL"
            await self._sparql_update(sparql)
        except Exception:
            pass  # Best-effort cleanup

    def acquire_connection(self) -> ConnectionWrapper:
        return ConnectionWrapper(self)

    def _in_transaction(self):  # type: ignore[override]
        # SPARQL 1.1 does not support multi-statement transactions.
        # Return a context manager that is a no-op transaction wrapper.
        return _NoOpTransactionContext(self)

    # ------------------------------------------------------------------
    # SQL execution (translate to SPARQL then run)
    # ------------------------------------------------------------------

    async def execute_query(
        self, query: str, values: list | None = None
    ) -> tuple[int, Sequence[dict]]:
        """
        Translate a SQL query to SPARQL and execute it.

        Handles SELECT, DELETE, UPDATE, and COUNT queries generated by
        Tortoise's QuerySet infrastructure.
        """
        values = values or []
        query_type, sparql, columns = self.translator.translate(query, values)

        if query_type == "select":
            raw_count, bindings = await self._sparql_query(sparql)
            rows = self.translator.format_results(bindings, columns)
            return raw_count, rows

        if query_type == "count":
            _, bindings = await self._sparql_query(sparql)
            if bindings:
                count_val = list(dict(bindings[0]).values())[0]
                from .utils import from_rdf_binding
                count_int = from_rdf_binding(count_val) if isinstance(count_val, dict) else count_val
                count_int = int(count_int) if count_int is not None else 0
            else:
                count_int = 0
            return 0, [{"count": count_int}]

        if query_type == "exists":
            row_count, bindings = await self._sparql_query(sparql)
            return (1 if bindings else 0), []

        if query_type in ("delete", "update"):
            await self._sparql_update(sparql)
            return 1, []

        # Fallback: try as a raw SPARQL update
        await self._sparql_update(sparql)
        return 0, []

    async def execute_insert(self, query: str, values: list) -> Any:
        """
        Execute a SQL INSERT statement.

        NOTE: In practice the SparqlExecutor overrides ``execute_insert`` at
        the executor level, so this method is only invoked as a fallback.
        """
        sparql, pk_val = self.translator.translate_insert(query, values)
        await self._sparql_update(sparql)
        return pk_val

    async def execute_many(self, query: str, values: list[list]) -> None:
        for row_values in values:
            sparql, _ = self.translator.translate_insert(query, row_values)
            await self._sparql_update(sparql)

    async def execute_query_dict(self, query: str, values: list | None = None) -> list[dict]:
        _, rows = await self.execute_query(query, values)
        return [dict(r) for r in rows]

    async def execute_script(self, query: str) -> None:
        """Execute a raw SPARQL update (or a no-op DDL statement)."""
        q = query.strip()
        if not q or q.upper().startswith(("CREATE", "DROP", "ALTER", "PRAGMA")):
            return  # Ignore DDL — SPARQL stores have no tables
        await self._sparql_update(q)

    # ------------------------------------------------------------------
    # Raw SPARQL helpers (used by SparqlExecutor for direct SPARQL access)
    # ------------------------------------------------------------------

    async def _sparql_query(self, sparql: str) -> tuple[int, list[dict]]:
        """
        Send a SPARQL SELECT/ASK query to the endpoint and return
        ``(row_count, bindings_list)``.
        """
        self._ensure_session()
        params: dict[str, str] = {"query": sparql}
        if self.graph_uri:
            params["default-graph-uri"] = self.graph_uri

        headers = {"Accept": "application/sparql-results+json"}
        try:
            async with self._session.get(  # type: ignore[union-attr]
                self.query_endpoint, params=params, headers=headers
            ) as resp:
                await self._check_response(resp)
                data = await resp.json(content_type=None)
        except aiohttp.ClientError as exc:
            raise SparqlConnectionError(f"SPARQL query failed: {exc}") from exc

        bindings: list[dict] = data.get("results", {}).get("bindings", [])
        return len(bindings), bindings

    async def _sparql_update(self, sparql: str) -> None:
        """Send a SPARQL UPDATE statement to the update endpoint."""
        self._ensure_session()
        headers = {"Content-Type": "application/sparql-update"}
        params: dict[str, str] = {}
        if self.graph_uri:
            params["using-named-graph-uri"] = self.graph_uri

        try:
            async with self._session.post(  # type: ignore[union-attr]
                self.update_endpoint, data=sparql, headers=headers, params=params or None
            ) as resp:
                await self._check_response(resp)
        except aiohttp.ClientError as exc:
            raise SparqlConnectionError(f"SPARQL update failed: {exc}") from exc

    async def _generate_pk(self, table: str, pk_col: str, pk_field: Any) -> Any:
        """
        Generate the next available integer PK by querying the current MAX.

        For non-integer PKs (UUID etc.) this returns a UUID string.
        """
        import uuid as _uuid

        from tortoise.fields import BigIntField, IntField, SmallIntField

        if not isinstance(pk_field, (IntField, BigIntField, SmallIntField)):
            return str(_uuid.uuid4())

        pred_uri = self.translator.pred_uri(table, pk_col)
        sparql = (
            f"SELECT (MAX(?pk) AS ?max_pk)\n"
            f"WHERE {{\n"
            f"    ?s <{pred_uri}> ?pk .\n"
            f"}}"
        )
        try:
            _, bindings = await self._sparql_query(sparql)
            if bindings:
                from .utils import from_rdf_binding
                max_val = bindings[0].get("max_pk")
                if max_val is not None:
                    v = from_rdf_binding(max_val)
                    return int(v) + 1 if v is not None else 1
        except Exception:
            pass
        return 1

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _ensure_session(self) -> None:
        if self._session is None or self._session.closed:
            raise SparqlConnectionError(
                "No active SPARQL session.  "
                "Call create_connection() before executing queries."
            )

    @staticmethod
    async def _check_response(resp: aiohttp.ClientResponse) -> None:
        if resp.status >= 400:
            body = await resp.text()
            raise SparqlQueryError(
                f"SPARQL endpoint returned HTTP {resp.status}: {body[:500]}"
            )


# ---------------------------------------------------------------------------
# No-op transaction context (SPARQL has no real transactions)
# ---------------------------------------------------------------------------

class _NoOpTransactionContext:
    """Minimal async context manager that pretends to be a transaction."""

    def __init__(self, client: SparqlClient) -> None:
        self._client = client

    async def __aenter__(self) -> SparqlClient:
        logger.debug("SPARQL: begin transaction (no-op)")
        return self._client

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        if exc_type:
            logger.debug("SPARQL: rollback (no-op)")
        else:
            logger.debug("SPARQL: commit (no-op)")
