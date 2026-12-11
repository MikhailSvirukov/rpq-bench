# Preparing benchmark graphs and queries

These scripts prepare input for `rpq_paths_bench.py`. Run them from the
`rpq-benchmark` root with Python 3.10+ and SQLite 3.25+. They use the Python
standard library and do not execute the path algorithm.

## Output shared by all three graph converters

```text
OUTPUT/
  vertices.txt        # <original-name> positive-dense-vertex-ID
  edges.txt           # <original-label> positive-dense-label-ID
  format.json         # index base, namespace prefixes and matrix dimensions
  report.json         # input/filter/dedup counts and per-label edge counts
  report.txt
  graph/
    1.mtx             # one matrix for each positive label ID in edges.txt
    2.mtx
```

The completed Wikidata package additionally keeps `edges.txt` and `vertices.txt`
inside `graph/`. These are map files, not matrices; the benchmark reads only
numeric matrix filenames. Its `format.json` records the map paths relative to
the dataset root. Query preparation and competitor exporters support this
layout as well as the converters' default root-level maps.

Graph matrix files have this format:

```text
%%MatrixMarket matrix coordinate pattern general
%%GraphBLAS type bool
N N E
source-ID target-ID
...
```

IDs in maps and matrix coordinates start at **one**. All matrices have the
same dimension N, including vertices that become isolated. An encountered
forward label with no accepted edges still has a zero-entry matrix. Only
the `graph/` directory is passed to the benchmark as graph input; maps,
reports and query matrices belong outside it.

Deduplication compares the complete `(source, label, target)` triple in
SQLite. It removes exact duplicates across input batches; it does not merge
different labels between the same endpoints. Self-loops and genuine reciprocal
edges remain. No inverse matrices are generated: backward traversal is a
query operation, not an extra physical edge in the dataset. No redirects or
sameAs links are used to merge vertices.

Short names are obtained by removing only the declared dataset namespace.
Full IRIs can be reconstructed using `entity_uri_prefix` and
`predicate_uri_prefix` in `format.json`. Percent escapes, case and different
URI namespaces are not silently equated. Unicode IRI escapes are decoded.

The source and existing outputs are never overwritten. An output becomes
visible under its final name only after all maps, matrices and reports have
been written. An incomplete staging directory is removed on a handled error.

## Wikidata

```bash
python3 data-preparation/lagraph/convert_wikidata.py /data/truthy_direct_properties.nt.bz2 \
  --output /data/wikidata-lagraph \
  --work-dir /scratch/wikidata-lagraph-work \
  --workers 4 --batch-size 50000 --cache-mb 256
```

Input is one complete N-Triples triple per line, plain or gzip/bzip2/xz
compressed (detected by magic bytes). Literals, language/datatype suffixes,
blank nodes, Unicode IRI escapes and trailing comments are parsed; generic
multiline Turtle is not supported.

Selection is performed before names are shortened:

1. Register every canonical `http://www.wikidata.org/entity/Q<number>`
   subject or object of every valid input triple, **before filtering edges**.
   A vertex occurring only in a removed triple is therefore preserved.
2. Remove predicates containing `#`.
3. Remove explicitly marked inverse predicates: `^<IRI>`, `%<IRI>`,
   `<^IRI>`, `<%IRI>`, a local name beginning with `^` or `%`, or names such
   as `P31_r`, `P31_rev`, `P31_reverse`, `P31_bar`, `rev_P31`, `reverse_P31`
   and `bar_P31`. An ordinary edge with reversed endpoints is retained.
4. Keep only canonical `http://www.wikidata.org/prop/direct/P<number>`
   predicates. Other Wikidata property namespaces and HTTPS aliases are not
   merged into these names. Register the label before filtering endpoints.
5. Keep an edge only when both endpoints are canonical Q entities. Literals,
   blank nodes, property entities and external IRIs cannot become endpoints.
6. Remove exact duplicate triples and report their number explicitly.

Q/P numbers must be positive without leading zeros and fit signed 64-bit
integers. Vertex IDs follow numeric Q order; label IDs follow numeric P order.
Malformed lines stop the run by default. `--skip-invalid` explicitly skips
them and reports their count and examples.

Parser workers process bounded batches in parallel. Decompression and SQLite
writes remain sequential. The working database stores exact identities and
triples on disk; no full vertex dictionary is held in Python memory. Each
batch commits its counters and source position together. EOF is marked
`input_complete=true` before numbering/export, and long phases print progress.

After interruption, repeat the same command with `--resume`. Source/output/work
paths and filtering settings must match; worker/batch/cache settings can change.
Compressed input may need to decompress the committed prefix again. Once EOF
has been committed, exporting no longer needs to reopen the original source.
`--keep-work` retains the database after success. The split converter uses a
new checkpoint contract; old combined FLPQ/LAGraph checkpoints are rejected.
Already prepared combined datasets remain readable and need no reconversion.

Disk space includes the compressed source, SQLite database/journals, numbering
table, one vertex map and **one** set of matrix bodies. The decompressed source
is not saved. A matrix body needs at most approximately `E * (2*d + 2)` bytes
for d-digit vertex IDs; maps, headers and the database add more. `--min-free-gb`
keeps a checked free-space reserve (default 2 GiB); it is not a hard allocation
limit and cannot reserve space against other applications.

## YAGO2s

```bash
python3 data-preparation/lagraph/convert_yago.py /data/yago-full/yago-2.5.3-turtle.ttl \
  --output /data/yago-full-lagraph --work-dir /scratch/yago-full-work \
  --batch-size 50000 --cache-mb 256
```

Use the official **Full Turtle** export for the seven-query YAGO workload:
[yago-2.5.3-turtle.7z](https://yago-knowledge.org/data/yago2s/yago-2.5.3-turtle.7z).
The archive also contains `statistics.txt`; extract the TTL file explicitly:

```bash
7z e /data/yago-2.5.3-turtle.7z yago-2.5.3-turtle.ttl -o/data/yago-full
```

Adjust the source path in the conversion command to the extracted file.
Simple Turtle excludes metafacts and has no `hasSuccessor`/`hasPredecessor`
edges required by queries 5 and 6. Changing numeric label maps cannot restore
facts absent from that input. The official archive is 2,477,116,146 bytes; its
TTL member is 18,514,057,564 bytes, before any converter work/output files.

Input is a YAGO2s Full/Simple Turtle export with one complete triple per line;
`@base`/`BASE` and `@prefix`/`PREFIX` declarations are expanded. The default base
is `http://yago-knowledge.org/resource/`. Full-IRI N-Triples is accepted too.
Plain/gzip/bzip2/xz input is supported; extract `.7z` archives first. Multiline
Turtle and `;`/`,` abbreviations are rejected instead of being silently lost.

The Wikidata selection rules are applied to the YAGO namespace:

1. Register named subject/object IRIs in
   `http://yago-knowledge.org/resource/`, before edge filtering. Empty names,
   fragments, literals, blank nodes and external namespaces are excluded.
2. Remove predicates containing `#`, including RDF/RDFS/OWL/SKOS schema labels.
3. Remove explicit inverse markers as above; suffix/prefix conventions apply
   to any relation name, e.g. `knows_r` and `reverse_knows`.
4. Keep predicates in the YAGO resource namespace and register their labels.
5. Keep edges only between accepted named YAGO resources; remove exact duplicates.

Fact IDs such as `<id_57>` resolve against the YAGO base like other relative
IRIs. They are retained as named vertices, including subjects of metafacts.
Edges such as `<id_57> <hasSuccessor> <George_W._Bush> .` and the corresponding
`hasPredecessor` edges survive these filters. Fact-ID comments before a triple
are ignored; no synthetic edge between a fact ID and the original subject is
invented. Other metafacts are subject to the same selection: literal objects,
external objects and schema predicates containing `#` are still excluded.

Compile all seven queries against this newly exported graph's own maps:

```bash
python3 data-preparation/lagraph/prepare_queries.py \
  data-preparation/competitors/sources/yago.tsv \
  --vertices /data/yago-full-lagraph/vertices.txt \
  --edges /data/yago-full-lagraph/edges.txt \
  --output /data/yago-full-queries
```

Do not use `--skip-missing` for this full workload. Successful preparation
reports `"ready": 7` and creates directories `1` through `7`; an absent mapping
remains an error. Reuse these automata for all three path semantics. They are
independent of the MillenniumDB/PathFinder readable named-node export.

The original spelling after the known namespace prefix becomes the map key.
No arbitrary final-slash truncation, percent decoding or schema aliasing is
performed. Unicode names and slash-containing local names retain their identity.
Dense vertex/label IDs follow binary lexicographic order of these names.
This entity-only graph intentionally differs from older conversions that
treated literal values as graph vertices; regenerate queries from its maps.

## Pokec

```bash
python3 data-preparation/lagraph/convert_pokec.py /data/soc-pokec-relationships.txt.gz \
  --nodes /data/soc-pokec-profiles.txt.gz \
  --output /data/pokec-lagraph --work-dir /scratch/pokec-work
```

The relationship file contains exactly two nonnegative integer IDs per line.
Blank lines and lines beginning with `#` are ignored. The node catalogue is
the profile file (first whitespace-separated field is the ID) or a one-ID-per-line
list. It preserves users with no retained relationships. If the complete original
ID domain is known instead, use `--num-vertices N --id-base 1` (or `0`). One of
these two catalogue options is required: an edge list alone cannot identify
missing isolated users. Relationship endpoints absent from the catalogue are
an error, so accidentally mixing dumps does not silently change the vertex set.

The single label is `friend` (`--label` overrides it). There are no RDF predicate
names or explicit inverse-label records in this source format, so their filters
do not apply. Directed reciprocal friendships and loops are kept; only exact
duplicate directed pairs are removed. Vertex IDs follow numeric original-ID
order, including noncontiguous IDs; the map stores the original numbers.

YAGO and Pokec use bounded batches and an exact SQLite store. Working directories
default to `<output>.work`, next to the output. RAM is bounded by batch contents
and the configured cache, while temporary SQL storage and final files consume
disk space. Failed working databases remain available for inspection, but these
two converters currently have no `--resume` mode; a new attempt needs a new or
explicitly cleared work directory. Source files remain unchanged.

## Preparing query automata

```bash
python3 data-preparation/lagraph/prepare_queries.py /data/set_II.txt \
  --vertices /data/wikidata-lagraph/vertices.txt \
  --edges /data/wikidata-lagraph/edges.txt \
  --output /data/wikidata-queries --skip-missing
```

Input is a path triple `source expression destination` per line, optionally
prefixed with `original_id,`. A TSV-style unnumbered file uses physical line
numbers as IDs. Operators are `/`, `|`, `*`, `+`, `?`, `^` and parentheses;
`<%IRI>` also denotes inverse traversal. Thompson construction, determinization
and minimization produce an epsilon-free automaton. Each numbered query directory
contains `raw.txt`, `meta.txt` and signed-label matrix files. Matrix state IDs
are one-based. Negative label filenames represent inverse query steps.

For `rpq-latest`, exactly one endpoint must be fixed. Both-variable and
both-fixed rows are recorded as skipped. Required vertex and label mappings
are read without keeping the whole vertex table in memory. The neighbouring
`format.json` supplies exact prefixes, so unrelated namespaces are never matched
just because they end in the same name. `--local-names` is available for legacy
maps without namespace metadata; use it only with consistently shortened inputs.

Missing mappings are errors unless `--skip-missing` is supplied; then conversion
continues with the remaining queries and records every omitted ID/reason in
`manifest.tsv`. Empty stored label matrices are valid and do not cause a skip.

## Other engines and checks

### Pokec query workload

`prepare_pokec_queries.py` compiles all 330 queries from the bundled original
PathFinder workload: 11 fixed source vertices x 30 inclusive length bounds
`1..n`. It preserves the original IDs and looks up the dense source IDs in
`vertices.txt`. Its input and supporting metadata live under
`../competitors/sources/`; no external checkout is required.

```bash
python3 data-preparation/lagraph/prepare_pokec_queries.py \
  --vertices /data/pokec-lagraph/vertices.txt \
  --edges /data/pokec-lagraph/edges.txt \
  --output /data/pokec-queries
```

The default graph label is `friend`, corresponding to the original `Knows`.
Pass `--label` if the graph was prepared with another relation name. The
adapter expands each bounded repetition into mandatory and optional steps;
the deterministic automaton accepts exactly the original length interval.
Missing mappings stop preparation unless `--skip-missing` is explicitly supplied.

[../competitors/README.md](../competitors/README.md) documents three exporters
from this LAGraph layout to MillenniumDB 1.0.0, PathFinder and FalkorDB, including
`--validate`, import instructions and the Wiki/YAGO/Pokec native query files.

```bash
python3 -m unittest discover -s data-preparation/lagraph/tests -v
```

Checks use tiny synthetic graphs, including isolates, loops, reciprocal edges,
duplicate batches, namespace filters, malformed input, mapping/query identity,
compressed input, checkpoint restart and all three external export formats.
They do not load large datasets or start database servers.


The completed Wikidata LAGraph package omits its 7,211 zero-entry graph matrix
files, while keeping the full `edges.txt` alphabet and stable IDs. Its
`format.json` lists `omitted_empty_label_ids`. The updated benchmark supports
these implicit empty relations, including nullable queries; `--verify` rejects
undeclared missing matrices. Fresh raw converters still retain empty files by
default. This package cleanup does not change the FLPQ dataset.
