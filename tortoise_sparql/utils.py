"""RDF/SPARQL utility functions for value conversion."""

from __future__ import annotations

import datetime
import decimal
import uuid

RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDF_TYPE = f"{RDF_NS}type"
XSD_NS = "http://www.w3.org/2001/XMLSchema#"


def to_rdf_literal(value: object) -> str:
    """
    Convert a Python value to an RDF literal string suitable for use in
    SPARQL INSERT DATA statements (uses full XSD URI datatypes).
    """
    if value is None:
        return '""'
    if isinstance(value, bool):
        return f'"{"true" if value else "false"}"^^<{XSD_NS}boolean>'
    if isinstance(value, int):
        return f'"{value}"^^<{XSD_NS}integer>'
    if isinstance(value, float):
        return f'"{value}"^^<{XSD_NS}double>'
    if isinstance(value, decimal.Decimal):
        return f'"{value}"^^<{XSD_NS}decimal>'
    if isinstance(value, datetime.datetime):
        iso = value.isoformat()
        if not value.tzinfo:
            iso += "Z"
        return f'"{iso}"^^<{XSD_NS}dateTime>'
    if isinstance(value, datetime.date):
        return f'"{value.isoformat()}"^^<{XSD_NS}date>'
    if isinstance(value, datetime.time):
        return f'"{value.isoformat()}"^^<{XSD_NS}time>'
    if isinstance(value, uuid.UUID):
        return f'"{value}"^^<{XSD_NS}string>'
    if isinstance(value, bytes):
        return f'"{value.hex()}"^^<{XSD_NS}hexBinary>'
    # String (default)
    escaped = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def to_sparql_filter_literal(value: object) -> str:
    """
    Convert a Python value to a SPARQL literal suitable for use in FILTER
    expressions.  Numeric types use bare notation; strings use quoted form.
    """
    if value is None:
        return '""'
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return str(value)
    if isinstance(value, decimal.Decimal):
        return str(value)
    if isinstance(value, datetime.datetime):
        iso = value.isoformat()
        if not value.tzinfo:
            iso += "Z"
        return f'"{iso}"^^xsd:dateTime'
    if isinstance(value, datetime.date):
        return f'"{value.isoformat()}"^^xsd:date'
    if isinstance(value, datetime.time):
        return f'"{value.isoformat()}"^^xsd:time'
    if isinstance(value, uuid.UUID):
        return f'"{value}"'
    if isinstance(value, bytes):
        return f'"{value.hex()}"'
    # String
    escaped = (
        str(value)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def from_rdf_binding(binding: dict) -> object:
    """
    Convert a SPARQL result binding dict (from JSON results format) to a
    native Python value.

    A binding looks like:
        {"type": "literal", "value": "42", "datatype": "xsd:integer"}
    or:
        {"type": "uri", "value": "http://example.org/Author/1"}
    """
    if not binding:
        return None

    btype = binding.get("type", "")
    value = binding.get("value", "")
    datatype = binding.get("datatype", "")

    if btype == "uri":
        # Return the local name from the URI (used for FK references stored as ints)
        if "/" in value:
            return value.rsplit("/", 1)[-1]
        return value

    # Typed literals
    int_types = {
        f"{XSD_NS}integer",
        f"{XSD_NS}int",
        f"{XSD_NS}long",
        f"{XSD_NS}short",
        f"{XSD_NS}byte",
        f"{XSD_NS}unsignedInt",
        f"{XSD_NS}unsignedLong",
        f"{XSD_NS}unsignedShort",
        f"{XSD_NS}positiveInteger",
        f"{XSD_NS}nonNegativeInteger",
    }
    if datatype in int_types:
        try:
            return int(value)
        except (ValueError, TypeError):
            return value

    if datatype in (f"{XSD_NS}float", f"{XSD_NS}double"):
        try:
            return float(value)
        except (ValueError, TypeError):
            return value

    if datatype == f"{XSD_NS}decimal":
        try:
            return decimal.Decimal(value)
        except Exception:
            return value

    if datatype == f"{XSD_NS}boolean":
        return value.lower() in ("true", "1", "yes")

    if datatype == f"{XSD_NS}dateTime":
        try:
            return datetime.datetime.fromisoformat(value.rstrip("Z"))
        except Exception:
            return value

    if datatype == f"{XSD_NS}date":
        try:
            return datetime.date.fromisoformat(value)
        except Exception:
            return value

    if datatype == f"{XSD_NS}time":
        try:
            return datetime.time.fromisoformat(value)
        except Exception:
            return value

    if datatype == f"{XSD_NS}hexBinary":
        try:
            return bytes.fromhex(value)
        except Exception:
            return value

    # Plain string or unknown datatype
    return value
