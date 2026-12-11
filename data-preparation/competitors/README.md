# LAGraph data exports and native path-query workloads

**MillenniumDB / PathFinder: new imports use readable named vertices and
relationship types.** The current MQL query files target this format. Statements
for the previous imports are preserved in `queries/legacy-import/`; they must
not be mixed with a new graph export. No database is modified by these tools.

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
2. Emits every mapped vertex, including isolated ones. Quad Model uses the
   readable local name as its named-node identifier and retains the original
   dense one-based ID in `id`, plus the local string in `iri`. FalkorDB keeps
   its numeric `Vertex.id` and local `iri` property.
3. Emits exactly one directed relationship per stored matrix coordinate,
   preserving loops and differently labelled edges between the same nodes.
4. Writes `conversion.json` with source counts, label names and target types,
   plus `IMPORT.txt` with the appropriate import command. It does not execute
   that command.

The converters neither deduplicate again nor create reverse relationships.
Inverse query steps traverse the original relationships backwards.

### Names and namespaces

Node identifiers in Quad Model are the graph's local names: `Q111`,
`Argentina`, `United_States`. Numeric Pokec names become `N_1632803` because
an MQL named-node identifier must begin with a letter. FalkorDB stores the
original dense numeric ID in `Vertex.id`. With `--id-type INTEGER`, the bulk loader stores
`id:ID` as an integer property (not a database-assigned internal ID).
FalkorDB queries bind constants through this property when the generator is
provided with the actual graph's `vertices.txt`; otherwise they use `iri`.
MillenniumDB and PathFinder bind constants directly by named-node identifier;
they do not search the `iri` property.

Both graph exports and generated queries use names **without URI prefixes**:
Wikidata `Q111` and `P31`, YAGO `Argentina` and `livesIn`, and Pokec's
original vertex number and `friend`. The shared `short_name` function strips
angle brackets and the known Wikidata/YAGO namespaces. Already shortened
names remain unchanged. Namespace metadata is never prepended; the optional
`--vertex-prefix` and `--label-prefix` specify additional input namespaces
to remove. Unknown full IRIs produce an error.

The property retains the name `iri`, but contains the local string. For example,
the exporter writes `Q111 :Vertex id:97 iri:"Q111"` when Q111 has dense ID 97,
and the MQL query uses `(Q111)`. A vertex's numeric position in the LAGraph
matrices is not used as its name. FalkorDB endpoint bindings remain unchanged.

Quad Model uses readable relationship types: `P31`, `P279`, `livesIn`, and
`friend`. The shared `quad_name` function preserves legal local identifiers.
Other names receive `N_` followed by their readable characters, with only
unsupported UTF-8 bytes escaped as `_XX`. The `N_` namespace is reserved:
underscores are escaped inside it, so `a-b`, `a_2Db`, and `N_a_2Db` stay
distinct. The Boolean tokens `true` and `false` are escaped too. No complete
URI or label is converted into an opaque `R<hex>` identifier.

The exporter and MQL generator use this same function for both endpoints and
types. New Quad Model exports declare `"naming": "quad-local-names-v2"`.
`conversion.json` records label names, exported types and counts; node records
retain the original ID and local name. FalkorDB's existing naming scheme and
query files are not changed by this update.

To resolve matrix coordinates to named endpoints, Quad Model conversion uses
two temporary disk-backed files: eight bytes per vertex for offsets, plus
the ASCII names and one separator byte per vertex. For 92,510,251 vertices,
the offset file is about 740 MB (706 MiB). These files live beside the new
output during conversion and are removed when it finishes or fails. The
converter does not build a graph-sized Python dictionary or change its input.

Existing imports with full URI properties or old hexadecimal types do not
match the new statements. Update the export and import together with the
queries; editing query files does not modify an imported database.

### Outputs and importing later

- MillenniumDB and PathFinder produce `graph.qm`, with explicit `:Vertex`
  declarations, `id` integer properties and local `iri` string properties,
  followed by typed directed edges.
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
It also checks ID bounds and node-ID uniqueness. For Quad Model, it checks
the declared named nodes against the ID-to-name lookup and compares every
exported edge, including its endpoint names and type, with the source matrix.
Input body counts must match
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
    wiki-all-trails.txt        # 576
    wiki-all-shortest.mql      # 576
    yago-all-acyclic.mql        # 7
    yago-all-trails.txt         # 7
    yago-all-shortest.mql       # 7
    pokec-all-acyclic.mql      # 330
    pokec-all-trails.mql       # 330
    pokec-all-shortest.mql     # 330
  pathfinder/                 # the same nine combinations, all with .mql suffix
  millenniumdb-limit-1000000/  # the same nine queries files, LIMIT 1000000
  legacy-import/              # preserved previous MillenniumDB/PathFinder files
  falkordb/
    wiki-all-trails.cypher        # 576
    yago-all-trails.cypher     # 7
    pokec-all-trails.cypher    # 330
```

Every query file uses the existing benchmark convention **`original_id,query`**,
with one complete native statement per line. Split each line at its **first**
comma; commas inside the query are part of its syntax. The statement ends in
`LIMIT 100000`. IDs retain the original values and gaps. Files are `.mql`
for MillenniumDB/PathFinder and `.cypher` for FalkorDB, except the two
historical MillenniumDB trails filenames ending in `.txt`. Extensions do
not change the statement language. Fresh generation consistently uses `.mql`.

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
are retained. Namespace prefixes are removed consistently in graph exports
and MQL queries.

### MQL relationship names

All nine files for each of MillenniumDB and PathFinder use readable types in the original regular
expressions, including inverses, alternatives, concatenations and length
bounds. Semantic selectors, path expressions, original query IDs and global
limits are retained. Fixed endpoints use named nodes directly.
For example:

```mql
MATCH (Q111)
  =[ALL TRAILS ?path (:P31/(:P279)*)]=>(?target)
RETURN ?path LIMIT 100000
```

The `P31` type is also written into `graph.qm` by
`lagraph_to_millenniumdb.py` and `lagraph_to_pathfinder.py`; changing the
statements alone does not rename relationships in an existing database.
The type names follow the [MillenniumDB v1.0.0 lexer](https://github.com/MillenniumDB/MillenniumDB/blob/v1.0.0/src/query/parser/grammar/mql/MQL_Lexer.g4).

### Pokec: the 330-query PathFinder workload

Pokec comes from the original
[`queries/pathfinder/pokec_all_trails.txt`](https://github.com/BFFV/PathFinder/blob/ff3d4a9a3049c48c5b81415f998f8a07e2aa3cb1/queries/pathfinder/pokec_all_trails.txt)
in BFFV/PathFinder, copied byte for byte to `sources/pokec-pathfinder.txt`.
`sources/pokec-provenance.json` records the commit and file checksum.
`sources/pokec.tsv` is the equivalent path-triple input for our automaton compiler.

The 330 IDs preserve the original order: 11 fixed starting vertices for each
inclusive length interval `1..n`, n=1..30. The destination is variable. Original
Pokec numbers become named nodes `N_<original-number>` in MQL; they are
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

For MillenniumDB and PathFinder only, use `--mql-only`. This does not require
vertex maps, since endpoint names come from the query constants:

```bash
python3 data-preparation/competitors/prepare_queries.py \
  --mql-only --output NEW_MQL_QUERIES --limit 100000
```

Use `--limit 1000000` for the million-path variant. The checked-in files retain
their previous query text apart from names and endpoint bindings; fresh
generation may use different variable names or an equivalent explicit mode
such as `ALL SHORTEST WALKS`.

For a new MillenniumDB graph export:

```bash
python3 data-preparation/competitors/lagraph_to_millenniumdb.py \
  /path/to/LAGRAPH_DATASET /path/to/NEW_MDB_EXPORT --validate
```

Import the resulting `graph.qm` using `IMPORT.txt`, then use the current
`queries/millenniumdb/` or `queries/millenniumdb-limit-1000000/` files. Until
that new import is ready, use the corresponding files in
`queries/legacy-import/` with the old database. PathFinder follows the same
new named-node format through its own converter and `queries/pathfinder/`.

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
