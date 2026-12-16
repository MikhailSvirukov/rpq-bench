# Dataset preparation

Python scripts for Wikidata and YAGO2s, using Python 3.10+ and the standard
library. Run commands from the `rpq-benchmark` root. Preparation writes files;
it does not start database servers or import a database.

```text
data-preparation/
  lagraph/
    convert_wikidata.py       # original N-Triples -> matrices and maps
    convert_yago.py           # Full/Simple Turtle or N-Triples -> matrices and maps
    prepare_queries.py       # path triples + maps -> LAGraph query automata
    graph_store.py
    README.md
    tests/
  competitors/
    lagraph_to_millenniumdb.py  # one graph.qm for MDB and PathFinder
    lagraph_io.py               # shared identifiers and matrix reading
    prepare_queries.py         # common MQL plus PathFinder launcher triples
    sources/                   # Wikidata and YAGO workload inputs
    queries/
      mql-limit-100000/         # both datasets, three semantics
      mql-limit-1000000/        # the same queries with a larger global limit
      pathfinder-triples/      # one semantics-free file per dataset
      manifest.tsv
    README.md
    tests/
```

## Graph preparation

| Dataset | Raw input | Converter |
|---|---|---|
| Wikidata | Truthy direct-property N-Triples, optionally compressed | `lagraph/convert_wikidata.py` |
| YAGO2s | Full/Simple Turtle or N-Triples; Full Turtle for all seven queries | `lagraph/convert_yago.py` |

Raw converters preserve isolated vertices, self-loops and genuine reciprocal
edges. They remove exact duplicate triples, schema predicates containing `#`,
explicit inverse predicates and endpoints outside the selected namespace.
Filtering takes place before names are shortened. The output has one-based
Boolean matrices, `vertices.txt`, `edges.txt`, `format.json` and reports.
See [lagraph/README.md](lagraph/README.md) for detailed rules and commands.

The prepared matrices/maps are the common graph source for LAGraph and MDB.
No raw-dump conversion is needed merely to produce an MDB export:

```bash
python3 data-preparation/competitors/lagraph_to_millenniumdb.py \
  /data/wikidata-lagraph /data/wikidata-quad --validate
```

The result is one `graph.qm`, accepted by both MillenniumDB and PathFinder.
Vertices and types use short names such as `Q111`, `P31`, `Argentina`, and
`livesIn`. No URI or dense numeric-ID properties are written to the graph.
Each engine imports the same text graph into its own database directory.
See [competitors/README.md](competitors/README.md) for import examples.

## Query preparation

The bundled source lists contain 576 Wikidata and seven YAGO queries.
Original query numbers and workloads are preserved. For LAGraph, compile
these path triples using the actual graph maps:

```bash
python3 data-preparation/lagraph/prepare_queries.py \
  data-preparation/competitors/sources/yago.tsv \
  --vertices /data/yago-lagraph/vertices.txt \
  --edges /data/yago-lagraph/edges.txt \
  --output /data/yago-lagraph-queries
```

Generate all common MQL files and PathFinder launcher triples in a new directory:

```bash
python3 data-preparation/competitors/prepare_queries.py \
  --output /data/native-queries --limits 100000 1000000
```

MQL files contain `query_id,MATCH ... RETURN ?path LIMIT ...`. They work for
both engines and are separated by semantic: `ALL ACYCLIC`, `ALL TRAILS`,
`ALL SHORTEST WALKS`. Strip the numeric ID and first comma before sending a
statement to a server. The limit applies to the whole query.

PathFinder triples contain `query_id,source expression destination`, without
MATCH, RETURN, a semantic or a limit. Use them with a launcher that adds the
MQL wrapper. For our `simple` semantics the launcher must select **ALL ACYCLIC**,
not ALL SIMPLE. A ready MQL statement must not be wrapped a second time.

Both output formats use exactly the same identifier transformation as the graph
exporter. Source lists can retain full IRIs; known namespaces are removed during
preparation. Ready graph/query identifiers never contain full URI prefixes.

## Small checks

```bash
python3 -m unittest discover -s data-preparation/lagraph/tests -v
python3 -m unittest discover -s data-preparation/competitors/tests -v
```

These checks use small temporary files, not full datasets or database servers.
