# Quad Model graph and shared path queries

One exporter prepares a text `graph.qm` for MillenniumDB and PathFinder. One
query generator prepares MQL accepted by both engines, plus plain path triples
for PathFinder batch launchers. Python 3.10+ and the standard library suffice;
these scripts do not start engines, execute queries or import databases.

## Exporting the graph

Run from the `rpq-benchmark` root:

```bash
python3 data-preparation/competitors/lagraph_to_millenniumdb.py \
  /data/wikidata-lagraph /data/wikidata-quad --validate
```

The input is a prepared LAGraph dataset: `vertices.txt`, `edges.txt`,
`graph/<positive-label-ID>.mtx` or `.txt`, and optional `format.json`. Maps may
reside beside the matrices when the metadata specifies `graph/vertices.txt`
and `graph/edges.txt`. Source files are read only. The output must be a new
directory outside the input dataset.

The exporter writes:

```text
wikidata-quad/
  graph.qm
  conversion.json
  IMPORT.txt
```

The graph uses named vertices and readable relationship types:

```text
Q111 :Vertex
Q222 :Vertex
Q999 :Vertex
Q111->Q222 :P31
Q222->Q111 :P279
```

There are no `iri` or `id` properties. All mapped vertices, including isolates,
receive an explicit `:Vertex` record. Matrix coordinates are translated through
`vertices.txt`; a vertex's dense matrix position is not its exported name.
Self-loops, direction and differently labelled edges are preserved. No reverse
edges are added and no further deduplication is performed.

`--validate` re-reads every exported vertex and edge and compares it with the
source maps and matrices, including per-label counts. Explicitly declared omitted
empty matrices are accepted; undeclared missing matrices are errors. Conversion
publishes its directory only after export and optional validation succeed.

`conversion.json` records counts and the short relation names/types. The
identifier layout is `quad-local-names-v3`; previous imports with full URI
properties or opaque `R<hex>` types require their old matching query files.
Current files target this new named-node format only.

## Names

Graph export, MQL generation and triple generation share `short_name` and
`quad_name` from `lagraph_io.py`:

1. Remove angle brackets and the exact known Wikidata/YAGO namespace.
   Optional `--vertex-prefix` and `--label-prefix` specify another input namespace.
   Namespace metadata is never prepended. Unknown full IRIs are rejected.
2. Preserve legal local identifiers: `Q111`, `P31`, `Argentina`, `livesIn`.
3. For an identifier MQL cannot represent literally, use `N_` plus its readable
   letters/digits and escape unsupported UTF-8 bytes as `_XX`. For example,
   `Jean-Luc` becomes `N_Jean_2DLuc`. The `N_` namespace is reserved, and
   underscores inside it are escaped to prevent collisions. Boolean tokens
   `true` and `false` are escaped too. No entire URI is encoded as `R<hex>`.

This escaping is deterministic and used equally in graph records, fixed MQL
endpoints, path types, and PathFinder triples. The original source maps remain
available to interpret unusual names. No vertex or edge is dropped because its
local name requires escaping.

## Import examples (manual)

Use the same exported text for either engine:

```bash
mdb import /data/wikidata-quad/graph.qm /data/wikidata-mdb
pf-import /data/wikidata-quad/graph.qm /data/wikidata-pf -m quad
```

These commands are examples only; preparation does not execute them. Each engine
creates its own binary database; their binary database folders are not shared.
There is no separate PathFinder graph converter.

## Queries

```bash
python3 data-preparation/competitors/prepare_queries.py \
  --output /data/queries --limits 100000 1000000
```

`--wiki` and `--yago` override the bundled source files. Each input line is
`original_id,source path-expression destination`, with `<IRI>` or `<local-name>`
constants and variables. Operators `/`, `|`, `*`, `+`, `?`, `^` and parentheses
are parsed, inverse groups are normalized, and original IDs and path languages
are preserved. `--limit 100000` is an alias for a single selected limit. Output
must not already exist. Graph maps are not required for named-node queries.

```text
queries/
  mql-limit-100000/
    wiki-all-acyclic.mql       # 576 queries in each Wiki file
    wiki-all-trails.mql
    wiki-all-shortest.mql
    yago-all-acyclic.mql       # seven queries in each YAGO file
    yago-all-trails.mql
    yago-all-shortest.mql
  mql-limit-1000000/           # same six files, LIMIT 1000000
  pathfinder-triples/
    wiki.txt                  # 576 semantics-free rows
    yago.txt                  # seven semantics-free rows
  manifest.tsv
```

### Shared MQL

```text
1,MATCH (Q111)=[ALL TRAILS ?path (:P31/(:P279)*)]=>(?target) RETURN ?path LIMIT 100000
```

The numeric ID and first comma belong to the batch file, not to MQL. Send only
the statement starting with MATCH. Both engines accept the same files.

| Our semantic | Explicit MQL selector |
|---|---|
| simple: no repeated vertex | ALL ACYCLIC |
| trails: no repeated physical edge | ALL TRAILS |
| shortest: all minimum-length matching walks per endpoint pair | ALL SHORTEST WALKS |

The global LIMIT caps total returned paths per query. ALL is retained; no ANY
selector or DISTINCT is introduced. Shortest walks are not additionally filtered
by graph-level acyclicity. ACYCLIC differs from SIMPLE, which may permit returning
to the initial vertex. Syntax is the common RPQ subset of the
[MillenniumDB v1.1.1 grammar](https://github.com/MillenniumDB/MillenniumDB/blob/v1.1.1/src/query/parser/grammar/mql/MQL_Parser.g4)
and the [PathFinder grammar](https://github.com/BFFV/PathFinder/blob/main/pathfinder/src/query/parser/grammar/mql/MQL_Parser.g4).

### PathFinder launcher triples

```text
1,<Q111> (<P31>/(<P279>)*) ?target
```

These are input to a launcher that inserts MATCH, the path semantic, RETURN and
LIMIT. They are not executable MQL. Each dataset needs one file, reused for all
three semantics and both limits. Constant names and types are already transformed
to match `graph.qm`. The launcher must preserve them and map our simple mode to
ALL ACYCLIC. Do not pass complete MQL through a triple-to-MQL wrapper.

## Sources and checks

`sources/wiki.tsv` contains the 576 convertible category-II Wikidata queries
from [MillenniumDB's path-query challenge](https://github.com/MillenniumDB/path-query-challenge)
and [the accompanying paper](https://ceur-ws.org/Vol-3409/paper13.pdf).
The other ten of the 586 category-II queries had missing mappings in the prepared
graph and are outside this bundled workload. Query IDs are not renumbered.
`sources/yago.tsv` contains all seven queries from
[la-rpq's YAGO2s workload](https://github.com/SparseLinearAlgebra/la-rpq/blob/main/Datasets/Yago-2S/sparql-queries.txt).
Source namespace strings document original RDF identities; generated identifiers
are shortened by the rules above.

```bash
python3 -m unittest discover -s data-preparation/competitors/tests -v
```

These checks use small files; no engine binaries or complete datasets are needed.
