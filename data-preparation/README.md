# Dataset preparation tools

This directory contains all graph converters and query preparation for
**Wikidata, YAGO2s and Pokec**, together with exports for the comparison engines.
Run commands from the `rpq-benchmark` root with Python 3.10+; no database server
or engine executable is needed to prepare the files.

```text
data-preparation/
  lagraph/
    convert_wikidata.py       # original N-Triples -> LAGraph
    convert_yago.py           # original simple Turtle / N-Triples -> LAGraph
    convert_pokec.py          # original SNAP relationships + profiles -> LAGraph
    prepare_queries.py       # Wiki/YAGO path triples + graph maps -> automata
    prepare_pokec_queries.py  # 330 bounded PathFinder queries + maps -> automata
    README.md
    tests/
  competitors/
    lagraph_to_millenniumdb.py
    lagraph_to_pathfinder.py
    lagraph_to_falkordb.py
    prepare_queries.py
    sources/                 # original/normalized query inputs and provenance
    queries/
      millenniumdb/          # Wiki/YAGO/Pokec, three semantics each
      pathfinder/            # Wiki/YAGO/Pokec, three semantics each
      falkordb/              # Wiki/YAGO/Pokec, trails only
    README.md
```

## Graphs

| Dataset | Raw input | Script |
|---|---|---|
| Wikidata | Truthy direct-property N-Triples, optionally compressed | `lagraph/convert_wikidata.py` |
| YAGO2s | Simple Turtle export, or N-Triples | `lagraph/convert_yago.py` |
| Pokec | Directed SNAP relationships plus profiles/node catalogue | `lagraph/convert_pokec.py` |

The converters preserve isolated vertices, loops and genuine reciprocal edges,
and remove exact duplicate triples. Wiki/YAGO selection filters run before
shortening names; explicit reverse predicates and schema predicates containing
`#` are removed. Pokec has one relation and no RDF predicate fields. The scripts
write one-based LAGraph matrices and maps. Wikidata supports checkpoint restart.
See [lagraph/README.md](lagraph/README.md) for the exact rules and resource use.

The three `lagraph_to_*.py` exporters consume the same prepared LAGraph format
for **all three datasets**. `--validate` re-reads the generated data and checks
vertex and relationship counts. They produce files and import instructions;
they do not run an import. See [competitors/README.md](competitors/README.md).

## Queries

| Dataset | Queries per semantic | Source |
|---|---:|---|
| Wiki | 576 | Convertible MillenniumDB category-II queries |
| YAGO2s | 7 | Original la-rpq YAGO2s workload |
| Pokec | 330 | BFFV/PathFinder: 11 starting vertices x 30 upper length bounds |

MillenniumDB 1.0.0 and PathFinder have separate files for `ALL ACYCLIC`,
`ALL TRAILS`, and `ALL SHORTEST WALKS`. FalkorDB has trails files. There are
**21 native query files**, each with one semantic and `LIMIT 100000` per query.
Numbered lines use `original_id,query`; split at the first comma.
All three engines use readable relationship types: Wikidata `P31`, YAGO
`livesIn`, and Pokec `friend`. The exporters write these same names into the
graphs. Endpoint properties also use local names (`Q111`, `Argentina`, or
Pokec's original number), without URI prefixes. Graphs previously imported
with full URI properties or hexadecimal types require a matching export/import.

Regenerate all native statements:

```bash
python3 data-preparation/competitors/prepare_queries.py \
  --output /data/native-queries --limit 100000
```

For our algorithm, Wiki/YAGO inputs are compiled with
`data-preparation/lagraph/prepare_queries.py --vertices ... --edges ... --output ...`.
Pokec uses its dedicated adapter, which preserves the original source and
inclusive length range and looks up the actual dense graph IDs:

```bash
python3 data-preparation/lagraph/prepare_pokec_queries.py \
  --vertices /data/pokec-lagraph/vertices.txt \
  --edges /data/pokec-lagraph/edges.txt \
  --output /data/pokec-queries
```

The original PathFinder label `Knows` is mapped to the raw converter's default
`friend` label. If a different label was chosen during graph conversion, pass
`--label` to the LAGraph adapter and `--pokec-label` to native query generation.
Original Pokec vertex numbers are retained as source identities, even when the
graph's dense vertex IDs differ. Paths must have length 1 through n, n=1..30;
unbounded `+` or `*` would describe a different workload.

## Checks

```bash
python3 -m unittest discover -s data-preparation/lagraph/tests -v
python3 -m unittest discover -s data-preparation/competitors/tests -v
```

Checks use tiny graphs and query automata, including all 330 Pokec source/bound
combinations. They neither convert the full datasets nor execute a database.
Existing prepared datasets remain outside this code directory.
