# LAGraph data exports and native path-query workloads

These tools consume an already prepared LAGraph graph: `vertices.txt`,
`edges.txt`, and `graph/<positive-label-id>.mtx` (or `.txt`). They do not read
the original RDF dump, start database servers, or import data into databases.
The input directory is opened for reading only.

`format.json` may place maps alongside the matrices, for example
`"vertices_file": "graph/vertices.txt"` and `"edges_file": "graph/edges.txt"`.
The exporters resolve these paths relative to the dataset directory. The
prepared Wikidata package uses this layout. Without these fields, maps are
read from the dataset root as before.

## Engines and semantics

| Engine | Target | `simple` | `trails` | `shortest` |
|---|---|---|---|---|
| MillenniumDB | official `v1.0.0` | `ALL ACYCLIC` | `ALL TRAILS` | `ALL SHORTEST WALKS` |
| PathFinder | [BFFV/PathFinder, main](https://github.com/BFFV/PathFinder/tree/main) | `ALL ACYCLIC` | `ALL TRAILS` | `ALL SHORTEST WALKS` |
| FalkorDB | `v6.2.1` | — | Cypher trail enumeration | — |

ACYCLIC forbids every repeated vertex. It intentionally uses the explicit
ACYCLIC mode rather than GQL SIMPLE, which may allow the first vertex to
reappear at the end. Shortest queries return all minimum-length matching
walks for each endpoint pair; they do not impose a graph-level trail or
acyclic restriction. Every generated query ends with **`LIMIT 100000`**.
This is a global result limit for that query, not 100,000 paths per pair.
The mode remains ALL: no ANY selector is substituted.

The MQL modes and inverse syntax were checked against the
[MillenniumDB v1.0.0 grammar](https://github.com/MillenniumDB/MillenniumDB/blob/v1.0.0/src/query/parser/grammar/mql/MQL_Parser.g4)
and [PathFinder grammar](https://github.com/BFFV/PathFinder/blob/main/pathfinder/src/query/parser/grammar/mql/MQL_Parser.g4).
FalkorDB's [variable-length traversal implementation](https://github.com/FalkorDB/FalkorDB/blob/v6.2.1/graph/src/runtime/ops/cond_var_len_traverse.rs)
enumerates paths without repeated physical edges; vertices may repeat.

## Three data converters

Run from `rpq-benchmark/`, using Python 3.10 or newer. The converters
use only the standard library; `lagraph_io.py` is their shared implementation.

```bash
python3 data-preparation/competitors/lagraph_to_millenniumdb.py INPUT_LAGRAPH OUTPUT_MDB --validate
python3 data-preparation/competitors/lagraph_to_pathfinder.py INPUT_LAGRAPH OUTPUT_PATHFINDER --validate
python3 data-preparation/competitors/lagraph_to_falkordb.py INPUT_LAGRAPH OUTPUT_FALKORDB --validate
```

`INPUT_LAGRAPH` can be `wikidata2.0-release/wikidata-lagraph`. Outputs must be
new directories outside the input. A failed conversion never publishes a
partially converted output directory.

Each converter:

1. Reads graph dimensions and label IDs from the matrices and `edges.txt`.
2. Emits every mapped vertex, including isolated ones, with its original dense
   one-based ID and an `iri` property.
3. Emits exactly one directed relationship per stored matrix coordinate,
   preserving loops and differently labelled edges between the same nodes.
4. Writes `conversion.json` with source counts, label names and target types,
   plus `IMPORT.txt` with the appropriate import command. It does not execute
   that command.

The converters neither deduplicate again nor create reverse relationships.
Inverse query steps traverse the original relationships backwards.

### Names and namespaces

Node identifiers in Quad Model are `V<dense-id>`; FalkorDB stores the same
numeric ID in `Vertex.id`. With `--id-type INTEGER`, the bulk loader stores
`id:ID` as an integer property (not a database-assigned internal ID).
FalkorDB queries bind constants through this property when the generator is
provided with the actual graph's `vertices.txt`; otherwise they use `iri`.
MillenniumDB and PathFinder continue to bind by `iri`.

Short names such as `Q42` and `P31` are expanded using `entity_uri_prefix`
and `predicate_uri_prefix` in the input's `format.json`. Full IRIs remain
unchanged. For short-name maps without that metadata, provide the prefixes:

```bash
python3 data-preparation/competitors/lagraph_to_pathfinder.py YAGO_LAGRAPH YAGO_PATHFINDER \
  --vertex-prefix http://yago-knowledge.org/resource/ \
  --label-prefix http://yago-knowledge.org/resource/ --validate
```

The same prefix flags are available in all three converters. They must match
the maps being supplied. In particular, the YAGO queries below use full YAGO
resource IRIs; unexpanded short-name properties would not bind their endpoints.

All three engines use readable relationship types: Wikidata `P31`, `P279`, YAGO
`livesIn`, `isLocatedIn`, and Pokec `friend`. Only the two known Wikidata-direct
and YAGO-resource namespaces are shortened. Other IRIs and names that are not
identifiers accepted by the three engines use the hexadecimal encoding. The exporter rejects
collisions across the complete alphabet rather than merging distinct labels.
The query generator and exporter share this naming function. Original numeric
label IDs, IRIs and exported types remain in `conversion.json`.

The query files require exports with the same readable relationship types.
A graph previously imported with hexadecimal relationship types needs to be
exported/imported again; changing the query files alone does not rename its
relationships. Node identifiers, `iri` properties and the CSV schema retain
their previous format.

### Outputs and importing later

- MillenniumDB and PathFinder produce `graph.qm`, with explicit `:Vertex`
  declarations and `iri` string properties, followed by typed directed edges.
  Both engines use identical data text, including readable relationship types
  (`P31`, `livesIn`, `friend`) and vertex identifiers, so the same exported
  `.qm` can be used for either. Their import commands differ.
- FalkorDB produces `Vertex.csv` with `id:ID,iri:STRING`, and `E<label-id>.csv`
  files with `:START_ID,:END_ID`. `IMPORT.txt` maps each relation CSV to the
  readable relationship type using the official loader's
  `--relations-with-type` option. Empty relation CSVs are retained for counting
  but omitted from the loader command. All nodes, including isolates, are
  imported through `Vertex.csv`.

Import command references:
[MillenniumDB](https://github.com/MillenniumDB/MillenniumDB/tree/v1.0.0),
[PathFinder](https://github.com/BFFV/PathFinder/blob/main/pathfinder/README.md),
[FalkorDB bulk loader](https://github.com/FalkorDB/falkordb-bulk-loader).

### What `--validate` checks

The flag re-reads the converted files and compares their actual vertex and
relationship counts with the original input, separately for every label.
It also checks ID bounds and node-ID uniqueness. Input body counts must match
their matrix headers even without the flag. The vertex uniqueness bitmap uses
one bit per vertex, about 12 MB for the current Wikidata graph; no full
vertex-name dictionary is loaded into memory.

This verifies the exported files. It does not connect to a database or claim
that an import has been executed successfully.

## Query files: one semantic per file

```text
queries/
  millenniumdb/
    wiki-all-acyclic.mql       # 576 queries
    wiki-all-trails.mql        # 576
    wiki-all-shortest.mql      # 576
    yago-all-acyclic.mql        # 7
    yago-all-trails.mql         # 7
    yago-all-shortest.mql       # 7
    pokec-all-acyclic.mql      # 330
    pokec-all-trails.mql       # 330
    pokec-all-shortest.mql     # 330
  pathfinder/                 # the same nine workload/semantic combinations
  falkordb/
    wiki-all-trails.cypher        # 576
    yago-all-trails.cypher     # 7
    pokec-all-trails.cypher    # 330
```

Every query file uses the existing benchmark convention **`original_id,query`**,
with one complete native statement per line. Split each line at its **first**
comma; commas inside the query are part of its syntax. The statement ends in
`LIMIT 100000`. IDs retain the original values and gaps. Files are `.mql`
for MillenniumDB/PathFinder and `.cypher` for FalkorDB.

`queries/manifest.tsv` records the semantic and implementation used by every
query. Its implementation column distinguishes ordinary native patterns from
the exact DFA-filter fallback for FalkorDB. The manifest is metadata, not an
additional mixed-semantic query file.

Wiki uses the **576 convertible category-II queries** of the
[MillenniumDB Path Query Challenge](https://github.com/MillenniumDB/path-query-challenge),
described in the [challenge paper](https://ceur-ws.org/Vol-3409/paper13.pdf).
The ten missing-map queries are omitted consistently with the LAGraph package.
This is the single-endpoint workload, separate from FLPQ's any-any subset.

YAGO uses exactly the **seven original queries** in
[la-rpq/Datasets/Yago-2S/sparql-queries.txt](https://github.com/SparseLinearAlgebra/la-rpq/blob/main/Datasets/Yago-2S/sparql-queries.txt).
Constants and the complete property-path expressions, including inverses,
are retained. Short names are expanded only for their known Wikidata namespace.

### MQL relationship names

All nine files for each of MillenniumDB and PathFinder use readable types in the original regular
expressions, including inverses, alternatives, concatenations and length
bounds. `ALL ACYCLIC`, `ALL TRAILS`, `ALL SHORTEST WALKS`, endpoint `iri`
properties, original query IDs and `LIMIT 100000` retain their meaning.
For example:

```mql
MATCH (?source:Vertex {iri:"http://www.wikidata.org/entity/Q111"})
  =[ALL TRAILS ?path (:P31/(:P279)*)]=>(?target:Vertex)
RETURN ?path LIMIT 100000
```

The `P31` type is also written into `graph.qm` by
`lagraph_to_millenniumdb.py` and `lagraph_to_pathfinder.py`; changing the
statements alone does not rename relationships in an existing database. Original IRIs remain in `conversion.json`.
The type names follow the [MillenniumDB v1.0.0 lexer](https://github.com/MillenniumDB/MillenniumDB/blob/v1.0.0/src/query/parser/grammar/mql/MQL_Lexer.g4).

### Pokec: the 330-query PathFinder workload

Pokec comes from the original
[`queries/pathfinder/pokec_all_trails.txt`](https://github.com/BFFV/PathFinder/blob/ff3d4a9a3049c48c5b81415f998f8a07e2aa3cb1/queries/pathfinder/pokec_all_trails.txt)
in BFFV/PathFinder, copied byte for byte to `sources/pokec-pathfinder.txt`.
`sources/pokec-provenance.json` records the commit and file checksum.
`sources/pokec.tsv` is the equivalent path-triple input for our automaton compiler.

The 330 IDs preserve the original order: 11 fixed starting vertices for each
inclusive length interval `1..n`, n=1..30. The destination is variable. Original
Pokec numbers bind through the exported `iri` property by default; they are
not assumed to equal dense graph IDs. Supplying `--pokec-vertices` resolves
them to the graph's actual numeric `Vertex.id` in FalkorDB queries. The original relation `Knows` is mapped to `friend`,
the default label of our raw Pokec converter. Set `--pokec-label` when that
converter was run with a different `--label`.

MillenniumDB and PathFinder retain the native `{1,n}` bound in all three mode
files. FalkorDB retains `*1..n` in its trail patterns. No bound is replaced by
an unbounded `+` or `*`. Every statement retains the global `LIMIT 100000`.
The seven Pokec files bring the complete directory to **21 query files**.

The original Pokec file and generated statements retain their upstream
provenance; this relocation does not assign them a new licence. The one-edge
Pokec FLPQ query is a separate workload and is not used here.

### FalkorDB's general-RPQ fallback

553 Wiki queries and all seven YAGO queries use ordinary native Cypher
patterns. Consecutive repetitions of the same directed label set are combined
into one exact length interval: six optional `P279` steps become `P279*0..6`.
The original edge directions are retained, including inverse steps.

A native variable-length segment excludes repeated physical edges within
itself. Anonymous segments can reuse an edge across different portions of
the same pattern. When relation types overlap between segments, a complete-path
predicate explicitly rejects that reuse:

```cypher
WHERE all(edge IN relationships(p)
          WHERE single(other IN relationships(p) WHERE id(other)=id(edge)))
```

This checks edge identity, while allowing repeated vertices. Segments with
disjoint relationship types need no extra check. `RETURN DISTINCT p` removes
duplicate bindings of the same complete path through different partitions;
it does not by itself enforce trails.

The other 23 Wiki queries have a shape that cannot be written as a simple
linear Cypher pattern. Their statements enumerate trails and apply an exact
DFA acceptance predicate to the relationship sequence and directions. The
predicate handles inverses, ambiguous self-loop direction and the empty
word. Its implementation marker in `queries/manifest.tsv` is `native-trails-with-dfa-filter`.

This fallback preserves trail result semantics, but it may explore many
irrelevant trails before filtering them. Its timings must be distinguished
from those of an engine with native regular-language traversal. No approximate
ALL SHORTEST translation is supplied for FalkorDB.

## Regeneration and verification

From the repository root:

```bash
python3 data-preparation/competitors/prepare_queries.py \
  --wiki data-preparation/competitors/sources/wiki.tsv \
  --yago data-preparation/competitors/sources/yago.tsv \
  --pokec data-preparation/competitors/sources/pokec-pathfinder.txt \
  --wiki-vertices /path/to/WIKI/graph/vertices.txt \
  --yago-vertices /path/to/YAGO/graph/vertices.txt \
  --pokec-vertices /path/to/POKEC/graph/vertices.txt \
  --output NEW_QUERY_DIRECTORY --limit 100000
```

The generator reuses the repository's standard-library RPQ parser/compiler;
keep the `data-preparation/lagraph/prepare_queries.py` module alongside
this repository layout when regenerating. The three data converters do not
depend on that module.

The three `--*-vertices` flags are optional and affect only FalkorDB queries.
They stream the indicated one-based map and retain only endpoint constants.
A missing required constant is an error. Without a map, a clear message is
printed and that workload uses `iri`; no numeric IDs are guessed.
`--falkor-only` generates just the three FalkorDB files and their manifest.

The bundled Wiki file uses numeric IDs from
`wikidata2.0-release/wikidata-lagraph/graph/vertices.txt` (92,510,251 vertices).
For example, `Q111` maps to **97** in this graph. IDs from another conversion
or from older Cypher workloads must not be copied into these statements.
The bundled YAGO and Pokec files use readable types and `iri` bindings until
their current vertex maps are supplied. All three remain complete trail
queries with a global `LIMIT 100000`.

Tests cover synthetic exports, isolated vertices, loops, different labels,
and invalid matrix counts. The optional runtime checker parses and plans
all generated FalkorDB statements and compares small-graph results with an
independent exhaustive trail traversal:

```bash
python3 -m unittest discover -s data-preparation/competitors/tests -v
python3 data-preparation/competitors/tests/check_falkor_runtime.py \
  --container YOUR_DISPOSABLE_FALKORDB_CONTAINER \
  --queries data-preparation/competitors/queries
```

The checker uses `docker exec` and `redis-cli` inside the named container.
It creates and deletes its own uniquely named graph. Full dataset imports
and full workload execution are not part of this check.

### Reuse of the bundled sources

The bundled `sources/wiki.tsv` contains the 576 mapped challenge category-II
queries from the prepared Wikidata graph; it preserves original IDs. The YAGO
source is the seven-query la-rpq workload linked above. These sources and the
generated statements are research data with their own upstream licensing;
moving them here does not change their licence. The challenge query licence
was supplied as CC BY 4.0; its upstream repository has no root LICENSE file,
so confirm the permission for redistribution before publication. This workload
does not contain the GPL Ring-RPQ any-any queries used by the separate FLPQ set.


Prepared datasets may explicitly omit zero-entry matrix files by listing their
numeric IDs in `format.json` as `omitted_empty_label_ids`. These IDs remain in
the input alphabet map, but exporters emit relationships only for the stored
non-empty relations. An undeclared missing matrix remains an error. No vertex
or relationship counts change when known empty relations are omitted.
