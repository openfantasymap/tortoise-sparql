# tortoise-sparql

A [Tortoise ORM](https://tortoise.github.io/) contrib backend that lets you use any **SPARQL 1.1 HTTP endpoint** (Apache Jena Fuseki, Virtuoso, GraphDB, Stardog, …) as the persistence layer for your async Python applications.

## How it works

Tortoise ORM generates SQL queries internally via [pypika-tortoise](https://github.com/tortoise/pypika-tortoise).
`tortoise-sparql` intercepts those queries and translates them to SPARQL 1.1 queries on the fly, using a configurable **base URI** as the RDF namespace.

### RDF mapping

| SQL concept | RDF concept |
|---|---|
| Table `author` | Class `{base_uri}author` |
| Row with `id = 42` | Subject `{base_uri}author/42` |
| Column `name` | Predicate `{base_uri}author#name` |
| `NULL` value | Missing triple (field omitted from graph) |
| Foreign key `book.author_id` | Integer predicate referencing `{base_uri}author/{id}` |

### Query translation

| SQL | SPARQL |
|---|---|
| `SELECT … FROM "t" WHERE …` | `SELECT … WHERE { ?_s a <class> . OPTIONAL { … } FILTER(…) }` |
| `INSERT INTO "t" (…) VALUES (…)` | `INSERT DATA { <uri> a <class> ; <pred> <lit> . }` |
| `UPDATE "t" SET … WHERE "id"=$1` | `DELETE { <uri> <pred> ?old } INSERT { <uri> <pred> <new> } WHERE { … }` |
| `DELETE FROM "t" WHERE "id"=$1` | `DELETE WHERE { <uri> ?p ?o }` |
| `SELECT COUNT(…) FROM "t" WHERE …` | `SELECT (COUNT(DISTINCT ?_s) AS ?count) WHERE { … }` |

## Installation

```bash
pip install tortoise-sparql
```

## Quick start

```python
from tortoise import Tortoise, fields, Model

class Author(Model):
    id   = fields.IntField(pk=True)
    name = fields.CharField(max_length=100)
    email = fields.CharField(max_length=200, null=True)

    class Meta:
        table = "author"

async def main():
    await Tortoise.init(
        connections={
            "default": {
                "engine": "tortoise_sparql",
                "credentials": {
                    "host": "localhost",
                    "port": 3030,
                    "database": "myds",          # Fuseki dataset name
                    "base_uri": "http://example.org/",
                },
            }
        },
        modules={"models": ["__main__"]},
    )

    # Standard Tortoise ORM API — no changes needed
    author = await Author.create(name="Ada Lovelace", email="ada@example.org")
    print(author.id)           # auto-generated integer PK
    found = await Author.get(name="Ada Lovelace")
    await found.delete()

    await Tortoise.close_connections()
```

### Using a URL helper

```python
from tortoise_sparql import build_sparql_config

config = build_sparql_config(
    "sparql://localhost:3030/myds?base_uri=http://example.org/"
)
# config == {"host": "localhost", "port": 3030, "database": "myds",
#            "base_uri": "http://example.org/", ...}
```

## Configuration reference

| Parameter | Default | Description |
|---|---|---|
| `host` | `"localhost"` | SPARQL server hostname |
| `port` | `3030` | SPARQL server port |
| `database` | `"ds"` | Dataset / repository name |
| `base_uri` | `"http://tortoise.example.org/"` | Base URI for RDF resources |
| `graph_uri` | `None` | Optional named graph URI |
| `query_path` | `"/query"` | Path suffix for the SPARQL query endpoint |
| `update_path` | `"/update"` | Path suffix for the SPARQL update endpoint |
| `username` | `None` | HTTP Basic Auth username |
| `password` | `None` | HTTP Basic Auth password |
| `timeout` | `30` | Request timeout in seconds |

## Supported Tortoise features

| Feature | Support |
|---|---|
| CRUD (`create`, `get`, `filter`, `save`, `delete`) | ✅ Full |
| Filtering (`exact`, `contains`, `icontains`, `gt`, `lt`, `in`, `isnull`, …) | ✅ |
| Ordering (`order_by`) | ✅ |
| `LIMIT` / `OFFSET` pagination | ✅ |
| `count()` | ✅ |
| `exists()` | ✅ |
| `bulk_create()` | ✅ |
| `filter().delete()` (bulk delete) | ✅ |
| `filter().update()` (bulk update) | ✅ |
| `ForeignKey` (stored as integer ID) | ✅ Basic |
| `ManyToMany` | ⚠️ Partial (through-table as separate triples) |
| `select_related` / `prefetch_related` | ⚠️ Partial |
| Transactions | ❌ SPARQL 1.1 has no transaction support |
| Raw SQL queries | ❌ Use `db._sparql_query()` for raw SPARQL |
| Schema generation (`tortoise-orm generate`) | ❌ No DDL — use `generate_shacl()` for SHACL |

## SHACL schema generation

```python
from tortoise_sparql import SparqlSchemaGenerator
from tortoise import Tortoise

ctx = await Tortoise.init(...)
client = Tortoise.get_connection("default")
gen = SparqlSchemaGenerator(client)
shacl_ttl = gen.generate_shacl()
print(shacl_ttl)
```

## Running the tests

```bash
pip install -e ".[dev]"
pytest
```

The test suite uses `aioresponses` to mock the SPARQL HTTP endpoint, so **no
running Fuseki instance is required**.

## License

MIT
