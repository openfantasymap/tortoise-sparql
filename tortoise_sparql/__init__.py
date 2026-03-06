"""
tortoise-sparql
===============

A Tortoise ORM contrib backend that connects to any SPARQL 1.1 HTTP endpoint
(Apache Jena Fuseki, Virtuoso, GraphDB, …) and translates Tortoise ORM
queries to SPARQL at runtime.

Usage
-----
Register the engine in your Tortoise configuration::

    await Tortoise.init(
        connections={
            "default": {
                "engine": "tortoise_sparql",
                "credentials": {
                    "host": "localhost",
                    "port": 3030,
                    "database": "myds",
                    "base_uri": "http://example.org/",
                }
            }
        },
        modules={"models": ["myapp.models"]},
    )

Public API
----------
- ``SparqlClient``       — the DB client (registered as ``client_class``).
- ``SparqlExecutor``     — the query executor.
- ``SparqlSchemaGenerator`` — the (no-op) schema generator.
- ``SqlToSparqlTranslator`` — the SQL→SPARQL translation engine.
- ``build_sparql_config``   — helper to parse a ``sparql://`` URL into a
                              Tortoise connection config dict.
"""

from __future__ import annotations

from urllib.parse import parse_qs, urlparse

from .client import SparqlClient
from .executor import SparqlExecutor
from .schema_generator import SparqlSchemaGenerator
from .translator import SqlToSparqlTranslator

__version__ = "0.1.0"
__all__ = [
    "SparqlClient",
    "SparqlExecutor",
    "SparqlSchemaGenerator",
    "SqlToSparqlTranslator",
    "build_sparql_config",
    "client_class",
]

# Wire up the executor and schema generator on the client class.
# Tortoise discovers these via the class attributes at init time.
SparqlClient.executor_class = SparqlExecutor
SparqlClient.schema_generator = SparqlSchemaGenerator

# ``client_class`` is what Tortoise looks for when loading a backend module.
client_class = SparqlClient


def build_sparql_config(url: str) -> dict:
    """
    Parse a SPARQL connection URL into a Tortoise connection config dict.

    URL format::

        sparql://[user:password@]host[:port]/dataset[?param=value&...]

    Supported query parameters:

    - ``base_uri``    RDF base URI (default: ``http://tortoise.example.org/``)
    - ``graph_uri``   Named graph URI (default: none)
    - ``query_path``  Path suffix for the query endpoint (default: ``/query``)
    - ``update_path`` Path suffix for the update endpoint (default: ``/update``)
    - ``timeout``     Request timeout in seconds (default: ``30``)

    Returns a dict suitable for use as a Tortoise connection ``credentials``
    value, e.g.::

        {"engine": "tortoise_sparql", "credentials": build_sparql_config(url)}

    Example::

        build_sparql_config(
            "sparql://admin:secret@localhost:3030/myds?base_uri=http://ex.org/"
        )
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("sparql", "sparql+http", "sparql+https"):
        raise ValueError(f"Unsupported URL scheme for SPARQL backend: {parsed.scheme!r}")

    qs = parse_qs(parsed.query)

    def _first(key: str, default: str) -> str:
        vals = qs.get(key)
        return vals[0] if vals else default

    credentials: dict = {
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 3030,
        "database": (parsed.path or "/ds").lstrip("/") or "ds",
        "base_uri": _first("base_uri", "http://tortoise.example.org/"),
        "query_path": _first("query_path", "/query"),
        "update_path": _first("update_path", "/update"),
        "timeout": int(_first("timeout", "30")),
    }
    if parsed.username:
        credentials["username"] = parsed.username
    if parsed.password:
        credentials["password"] = parsed.password
    graph_uri = _first("graph_uri", "")
    if graph_uri:
        credentials["graph_uri"] = graph_uri

    return credentials
