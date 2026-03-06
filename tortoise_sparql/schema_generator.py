"""
Tortoise ORM SPARQL backend — schema generator.

SPARQL triple stores do not use DDL (CREATE TABLE / DROP TABLE) statements.
This schema generator is a mostly-no-op implementation that:

- Skips SQL DDL entirely.
- Optionally creates/clears named graphs for ``generate_from_string`` and
  ``drop_all_tables``.
- Can emit SHACL NodeShapes describing the Tortoise models via
  ``generate_shacl()``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from tortoise.backends.base.schema_generator import BaseSchemaGenerator

if TYPE_CHECKING:
    from tortoise import Model

logger = logging.getLogger("tortoise.backends.sparql")


class SparqlSchemaGenerator(BaseSchemaGenerator):
    """
    Schema generator for the SPARQL backend.

    All DDL operations (CREATE TABLE / DROP TABLE) are silently ignored.
    The triple store's schema is derived implicitly from the data; optionally
    a SHACL description can be generated via ``generate_shacl()``.
    """

    DIALECT = "sparql"

    # Disable unsupported SQL features
    TABLE_CREATE_TEMPLATE = ""
    FIELD_TEMPLATE = ""

    def __init__(self, client: Any) -> None:
        super().__init__(client)

    # ------------------------------------------------------------------
    # Core interface — all no-ops for SPARQL
    # ------------------------------------------------------------------

    async def generate_from_string(self, creation_string: str) -> None:
        """Ignore SQL DDL; SPARQL stores need no table creation."""
        logger.debug("SparqlSchemaGenerator: ignoring DDL statement")

    async def get_create_schema_sql(self, safe: bool = False) -> str:  # type: ignore[override]
        """Return an empty string — no SQL DDL needed for SPARQL."""
        return ""

    async def create_all(self) -> None:  # type: ignore[override]
        """No-op: SPARQL datasets are created externally."""
        logger.info(
            "SparqlSchemaGenerator.create_all(): no DDL needed for SPARQL stores. "
            "Ensure your SPARQL endpoint is running and accessible."
        )

    async def drop_all_tables(self, safe: bool = True) -> None:  # type: ignore[override]
        """Clear all data in the endpoint by calling db_delete()."""
        await self.client.db_delete()

    # Silence abstract method requirements from the base class
    def _table_comment_generator(self, table: str, comment: str) -> str:
        return ""

    def _column_comment_generator(self, table: str, column: str, comment: str) -> str:
        return ""

    def _column_default_generator(self, table: str, column: str, default: Any) -> str:
        return ""

    def _escape_default_value(self, default: Any) -> str:
        return str(default)

    # ------------------------------------------------------------------
    # SHACL schema generation
    # ------------------------------------------------------------------

    def generate_shacl(self, models: list[type["Model"]] | None = None) -> str:
        """
        Generate a Turtle-formatted SHACL NodeShape description of the given
        Tortoise models (or all registered models if *models* is ``None``).

        The returned string can be loaded into any SHACL-aware triple store.
        """
        if models is None:
            from tortoise import Tortoise  # lazy import

            models = list(Tortoise.apps.get("models", {}).values())

        base_uri = self.client.base_uri
        lines: list[str] = [
            "@prefix sh: <http://www.w3.org/ns/shacl#> .",
            "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
            f"@prefix : <{base_uri}> .",
            "",
        ]

        for model in models:
            if not hasattr(model, "_meta"):
                continue
            meta = model._meta
            table = meta.db_table
            class_uri = f"{base_uri}{table}"
            shape_uri = f"{base_uri}{table}Shape"

            lines.append(f"<{shape_uri}>")
            lines.append("    a sh:NodeShape ;")
            lines.append(f'    sh:targetClass <{class_uri}> ;')

            field_shapes: list[str] = []
            for field_name, db_col in meta.fields_db_projection.items():
                field_obj = meta.fields_map[field_name]
                pred_uri = f"{base_uri}{table}#{db_col}"
                xsd_type = self._field_to_xsd(field_obj)

                prop_lines = [
                    "    sh:property [",
                    f'        sh:path <{pred_uri}> ;',
                ]
                if xsd_type:
                    prop_lines.append(f"        sh:datatype {xsd_type} ;")
                if not getattr(field_obj, "null", True):
                    prop_lines.append("        sh:minCount 1 ;")
                prop_lines.append("    ]")
                field_shapes.append("\n".join(prop_lines))

            if field_shapes:
                lines.extend(field_shapes)
                lines[-1] = lines[-1] + " ;"  # all but last need semicolons

            lines.append(".")
            lines.append("")

        return "\n".join(lines)

    @staticmethod
    def _field_to_xsd(field_obj: Any) -> str:
        """Return XSD datatype string for a Tortoise field."""
        from tortoise.fields import (
            BigIntField,
            BooleanField,
            CharField,
            DateField,
            DatetimeField,
            DecimalField,
            FloatField,
            IntField,
            SmallIntField,
            TextField,
            TimeField,
            UUIDField,
        )

        xsd = "http://www.w3.org/2001/XMLSchema#"
        mapping = {
            IntField: f"{xsd}integer",
            SmallIntField: f"{xsd}integer",
            BigIntField: f"{xsd}integer",
            FloatField: f"{xsd}double",
            DecimalField: f"{xsd}decimal",
            BooleanField: f"{xsd}boolean",
            CharField: f"{xsd}string",
            TextField: f"{xsd}string",
            DatetimeField: f"{xsd}dateTime",
            DateField: f"{xsd}date",
            TimeField: f"{xsd}time",
            UUIDField: f"{xsd}string",
        }
        for cls, xsd_type in mapping.items():
            if isinstance(field_obj, cls):
                return f"<{xsd_type}>"
        return ""
