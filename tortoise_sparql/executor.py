"""
Tortoise ORM SPARQL backend — query executor.

The ``SparqlExecutor`` overrides the key instance-level operations
(INSERT, UPDATE, DELETE) to build SPARQL directly from Tortoise model
metadata instead of relying on translated SQL.

Bulk and query operations (SELECT, COUNT, bulk DELETE/UPDATE) are handled
by the client's ``execute_query`` method, which performs SQL-to-SPARQL
translation transparently.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from tortoise.backends.base.executor import BaseExecutor

from .utils import to_rdf_literal

if TYPE_CHECKING:
    from tortoise import Model

logger = logging.getLogger("tortoise.backends.sparql")


class SparqlExecutor(BaseExecutor):
    """
    Executor for the SPARQL backend.

    Key responsibilities:
    - Build SPARQL INSERT DATA triples for new model instances.
    - Build SPARQL DELETE/INSERT for updates.
    - Build SPARQL DELETE WHERE for instance-level deletes.
    - Delegate SELECT, COUNT, bulk DELETE/UPDATE to ``db.execute_query``
      (handled by the SQL→SPARQL translator in ``SparqlClient``).
    """

    EXPLAIN_PREFIX = "# SPARQL EXPLAIN"

    # ------------------------------------------------------------------
    # INSERT
    # ------------------------------------------------------------------

    async def _process_insert_result(self, instance: "Model", results: Any) -> None:
        """Set the generated PK on the instance after insert."""
        pk_field = self.model._meta.pk
        if pk_field and pk_field.generated and results is not None:
            instance.pk = results

    async def execute_insert(self, instance: "Model") -> None:
        """Build and execute a SPARQL INSERT DATA from the model instance."""
        meta = self.model._meta
        table = meta.db_table
        pk_col = meta.db_pk_column
        pk_attr = meta.pk_attr
        pk_field = meta.pk

        # Collect all DB column values from the instance
        col_values: dict[str, Any] = {}
        for field_name, db_col in meta.fields_db_projection.items():
            field_obj = meta.fields_map[field_name]
            val = field_obj.to_db_value(getattr(instance, field_name, None), instance)
            col_values[db_col] = val

        # Generate PK if the field is auto-generated and no PK was set
        if not instance._custom_generated_pk and pk_field.generated:
            pk_val = await self.db._generate_pk(table, pk_col, pk_field)
            col_values[pk_col] = pk_val
        else:
            pk_val = col_values.get(pk_col)

        sparql = self._build_insert_sparql(table, pk_val, col_values)
        await self.db._sparql_update(sparql)
        await self._process_insert_result(instance, pk_val)

    def _build_insert_sparql(
        self, table: str, pk_val: Any, col_values: dict[str, Any]
    ) -> str:
        """Construct a SPARQL INSERT DATA statement."""
        base_uri = self.db.base_uri
        instance_uri = f"{base_uri}{table}/{pk_val}"
        class_uri = f"{base_uri}{table}"

        triples: list[str] = [f"<{instance_uri}> a <{class_uri}>"]
        for col, val in col_values.items():
            if val is None:
                continue
            pred = f"{base_uri}{table}#{col}"
            triples.append(f"<{instance_uri}> <{pred}> {to_rdf_literal(val)}")

        triples_str = " .\n    ".join(triples) + " ."
        return f"INSERT DATA {{\n    {triples_str}\n}}"

    # ------------------------------------------------------------------
    # BULK INSERT
    # ------------------------------------------------------------------

    async def execute_bulk_insert(
        self,
        instances: Iterable["Model"],
        batch_size: int | None = None,
    ) -> None:
        """Build a single SPARQL INSERT DATA for multiple model instances."""
        meta = self.model._meta
        table = meta.db_table
        pk_col = meta.db_pk_column
        pk_field = meta.pk
        base_uri = self.db.base_uri

        instance_list = list(instances)
        if not instance_list:
            return

        # Determine starting PK if auto-generating
        next_pk: Any = None
        if pk_field.generated:
            next_pk = await self.db._generate_pk(table, pk_col, pk_field)

        all_triples: list[str] = []

        for instance in instance_list:
            col_values: dict[str, Any] = {}
            for field_name, db_col in meta.fields_db_projection.items():
                field_obj = meta.fields_map[field_name]
                val = field_obj.to_db_value(getattr(instance, field_name, None), instance)
                col_values[db_col] = val

            if not instance._custom_generated_pk and pk_field.generated:
                pk_val = next_pk
                next_pk = next_pk + 1 if isinstance(next_pk, int) else next_pk
                col_values[pk_col] = pk_val
                instance.pk = pk_val
            else:
                pk_val = col_values.get(pk_col)

            instance_uri = f"{base_uri}{table}/{pk_val}"
            class_uri = f"{base_uri}{table}"
            all_triples.append(f"<{instance_uri}> a <{class_uri}>")

            for col, val in col_values.items():
                if val is None:
                    continue
                pred = f"{base_uri}{table}#{col}"
                all_triples.append(f"<{instance_uri}> <{pred}> {to_rdf_literal(val)}")

        if all_triples:
            triples_str = " .\n    ".join(all_triples) + " ."
            sparql = f"INSERT DATA {{\n    {triples_str}\n}}"
            await self.db._sparql_update(sparql)

    # ------------------------------------------------------------------
    # UPDATE (single instance)
    # ------------------------------------------------------------------

    async def execute_update(
        self,
        instance: "Model",
        update_fields: Iterable[str] | None,
    ) -> int:
        """Build and execute a SPARQL DELETE/INSERT for a model instance update."""
        meta = self.model._meta
        table = meta.db_table
        base_uri = self.db.base_uri

        pk_val = meta.pk.to_db_value(instance.pk, instance)
        instance_uri = f"{base_uri}{table}/{pk_val}"

        delete_parts: list[str] = []
        insert_parts: list[str] = []
        optional_parts: list[str] = []

        for field_name in update_fields or meta.fields_db_projection.keys():
            field_obj = meta.fields_map[field_name]
            if field_obj.pk or field_obj.generated:
                continue

            db_col = meta.fields_db_projection[field_name]
            pred = f"{base_uri}{table}#{db_col}"
            var = f"?_old_{db_col}"
            val = field_obj.to_db_value(getattr(instance, field_name, None), instance)

            delete_parts.append(f"<{instance_uri}> <{pred}> {var}")
            optional_parts.append(f"OPTIONAL {{ <{instance_uri}> <{pred}> {var} }}")
            if val is not None:
                insert_parts.append(f"<{instance_uri}> <{pred}> {to_rdf_literal(val)}")

        if not delete_parts:
            return 0

        delete_block = " .\n    ".join(delete_parts) + " ."
        insert_block = " .\n    ".join(insert_parts) + " ." if insert_parts else ""
        where_block = "\n    ".join(optional_parts)

        sparql = (
            f"DELETE {{\n    {delete_block}\n}}\n"
            f"INSERT {{\n    {insert_block}\n}}\n"
            f"WHERE {{\n    {where_block}\n}}"
        )
        await self.db._sparql_update(sparql)
        return 1

    # ------------------------------------------------------------------
    # DELETE (single instance by PK)
    # ------------------------------------------------------------------

    async def execute_delete(self, instance: "Model") -> int:
        """Delete a single model instance by its PK."""
        meta = self.model._meta
        table = meta.db_table
        base_uri = self.db.base_uri

        pk_val = meta.pk.to_db_value(instance.pk, instance)
        instance_uri = f"{base_uri}{table}/{pk_val}"

        sparql = f"DELETE WHERE {{\n    <{instance_uri}> ?p ?o .\n}}"
        await self.db._sparql_update(sparql)
        return 1

    # ------------------------------------------------------------------
    # EXPLAIN (no-op)
    # ------------------------------------------------------------------

    async def execute_explain(self, sql: str) -> Any:
        """SPARQL endpoints do not support EXPLAIN; return the translated SPARQL."""
        try:
            _, sparql, _ = self.db.translator.translate(sql, [])
            return f"-- Translated SPARQL:\n{sparql}"
        except Exception:
            return f"-- Could not translate: {sql}"
