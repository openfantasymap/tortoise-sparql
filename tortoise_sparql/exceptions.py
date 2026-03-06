"""Custom exceptions for the Tortoise ORM SPARQL backend."""

from __future__ import annotations


class SparqlBackendError(Exception):
    """Base exception for SPARQL backend errors."""


class SparqlTranslationError(SparqlBackendError):
    """Raised when a SQL query cannot be translated to SPARQL."""


class SparqlConnectionError(SparqlBackendError):
    """Raised when the SPARQL endpoint cannot be reached."""


class SparqlQueryError(SparqlBackendError):
    """Raised when a SPARQL query returns an error response."""
