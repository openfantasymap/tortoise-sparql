"""Shared fixtures for the tortoise-sparql test suite."""

from __future__ import annotations

import pytest


@pytest.fixture
def base_uri() -> str:
    return "http://test.example.org/"


@pytest.fixture
def translator(base_uri):
    from tortoise_sparql.translator import SqlToSparqlTranslator

    return SqlToSparqlTranslator(base_uri)
