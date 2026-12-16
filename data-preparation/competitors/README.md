# Quad Model graph and shared path queries

One exporter prepares a text `graph.qm` for MillenniumDB and PathFinder. One
query generator prepares MQL accepted by both engines, plus plain path triples
for PathFinder batch launchers. 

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

All mapped vertices, including isolates,
receive an explicit `:Vertex` record. Matrix coordinates are translated through
`vertices.txt`; a vertex's dense matrix position is not its exported name.
Self-loops, direction and differently labelled edges are preserved. No reverse
edges are added and no further deduplication is performed.

`--validate` re-reads every exported vertex and edge and compares it with the
source maps and matrices, including per-label counts. Explicitly declared omitted
empty matrices are accepted; undeclared missing matrices are errors. Conversion
publishes its directory only after export and optional validation succeed.


## Sources

`sources/wiki.tsv` contains the 576 convertible category-II Wikidata queries
from [MillenniumDB's path-query challenge](https://github.com/MillenniumDB/path-query-challenge)
and [the accompanying paper](https://ceur-ws.org/Vol-3409/paper13.pdf).
The other ten of the 586 category-II queries had missing mappings in the prepared
graph and are outside this bundled workload. Query IDs are not renumbered.
`sources/yago.tsv` contains all seven queries from
[la-rpq's YAGO2s workload](https://github.com/SparseLinearAlgebra/la-rpq/blob/main/Datasets/Yago-2S/sparql-queries.txt).
Source namespace strings document original RDF identities; generated identifiers
are shortened by the rules above.
