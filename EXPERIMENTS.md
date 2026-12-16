# RPQ path-enumeration experiments

These experiments compare LAGraph, MillenniumDB (MDB) and PathFinder under
all-shortest, vertex-simple/acyclic and trail semantics. The two tables summarize
the existing 08.12.2026 and 13.12.2026 runs. No new graph conversion or benchmark
execution was performed when preparing this document.

## Datasets and workloads

- **Wikidata:** the [Wikidata truthy direct-property N-Triples dump on Figshare](https://figshare.com/s/50b7544ad6b1f51de060),
  distributed as `truthy_direct_properties.nt.bz2`. This is the raw RDF source
  linked by the MillenniumDB Path Query Challenge, not a prepared matrix package.
- **YAGO2s 2.5.3:** the [official download page](https://yago-knowledge.org/downloads/yago-2s)
  provides [Simple Turtle](https://yago-knowledge.org/data/yago2s/yago-2.5.3-turtle-simple.7z)
  and [Full Turtle](https://yago-knowledge.org/data/yago2s/yago-2.5.3-turtle.7z).
  Full Turtle includes the metafacts required by `hasSuccessor` and `hasPredecessor`;
  Simple Turtle omits them. The exact archive/checksum used for the historical
  prepared YAGO graph should be recorded below rather than inferred from the
  current converter's defaults.

Wikidata queries come from the
[MillenniumDB Path Query Challenge repository](https://github.com/MillenniumDB/path-query-challenge)
and its [query collection](https://github.com/MillenniumDB/path-query-challenge/tree/master/queries).
The accompanying publication is Benjamín Farías, Carlos Rojas and Domagoj Vrgoč,
[*MillenniumDB Path Query Challenge*, AMW 2023](https://ceur-ws.org/Vol-3409/paper13.pdf).
It defines returning paths under different semantics, including all shortest
paths, all trails and paths without repeated nodes, with a recommended global
result limit of 100,000.

The comparisons use **574 Wikidata queries**, with exactly one endpoint fixed.
The checked-in prepared workload contains 576 queries; IDs **67 and 214** are
outside the 574-query comparison set. This comparison set is therefore smaller
than the paper's 586 type-II queries. It must not be described as the entire
original challenge workload. Original query IDs are retained.

The **seven YAGO queries** come from
[the la-rpq YAGO2s workload](https://github.com/SparseLinearAlgebra/la-rpq/blob/main/Datasets/Yago-2S/sparql-queries.txt).
Bundled workload sources and prepared native queries are under
[`data-preparation/competitors/`](data-preparation/competitors/README.md).
Our `simple` mode means no repeated vertex; its explicit MDB/PathFinder selector
is `ALL ACYCLIC`. Trails forbid repeated physical edges. Shortest returns all
minimum-length matching paths for each endpoint pair.

The current [preparation guide](data-preparation/README.md) documents namespace
filters, exact deduplication, one-based maps/matrices and named-node Quad Model
exports. Historical timings below retain the inputs used in their source runs;
changes to today's exporters do not retroactively change those inputs.

## Machine and execution environment

Fill in these fields before publishing or reproducing the measurements:

```text
Machine / host:                       [TODO]
CPU model and socket count:           [TODO]
Physical cores / logical threads:     [TODO]
RAM capacity:                        [TODO]
Storage model and filesystem:         [TODO]
Operating system / kernel:            [TODO]
Compiler / CMake versions:            [TODO]
GraphBLAS / OpenMP thread settings:   [TODO]
CPU affinity / NUMA configuration:    [TODO]
MDB version / commit and cache size:  [TODO]
PathFinder commit and cache size:     [TODO]
JIT cache location / initial state:   [TODO]
Dataset archive names / checksums:    [TODO]
Prepared graph counts / checksums:    [TODO]
```

The LAGraph runs record Release builds, GraphBLAS compact mode OFF, one warmup
pass and three measured passes. Reconstruction limits are 100,000 or 1,000,000
returned paths and an inclusive maximum length of 60,000 edges. Query/matrix
loading, prepared transposition and freeing returned paths are outside the
LAGraph public-call timer. These warmup/repetition settings are the settings of
our runs; they should be reported explicitly alongside the challenge workload.

## Implementations and versions

- **Without lazy matrix addition (08.12):** predecessors are accumulated in one
  matrix P during traversal. Recorded LAGraph commit:
  [`8cc239584d6cc52d55bcfce8d2bdac9f964cb1b2`](https://github.com/MikhailSvirukov/LAGraph/commit/8cc239584d6cc52d55bcfce8d2bdac9f964cb1b2).
  The earlier implementation family is retained in
  [`svmk17/rpq-latest`](https://github.com/MikhailSvirukov/LAGraph/tree/svmk17/rpq-latest);
  the recorded commit, rather than that moving branch head, identifies the run.
  GraphBLAS commit:
  [`17990085aee002c4e318462eafc71a2cad03ce70`](https://github.com/DrTimothyAldenDavis/GraphBLAS/commit/17990085aee002c4e318462eafc71a2cad03ce70).
- **With lazy matrix addition (13.12):** traversal retains immutable candidate
  matrices C_i instead of eagerly merging all iterations into P. Boolean Seen
  tracks discovered configurations. Reconstruction reads predecessor records
  from the retained matrices and suppresses duplicate dependency triples.
  Here “lazy addition” describes postponing the combined predecessor view; it
  is not the GraphBLAS blocking/nonblocking execution setting.
  Recorded LAGraph commit:
  [`89f98adf827a7778e8be9cab671f270f729c65e6`](https://github.com/MikhailSvirukov/LAGraph/commit/89f98adf827a7778e8be9cab671f270f729c65e6).
  The maintained versions are
  [`main`](https://github.com/MikhailSvirukov/LAGraph/tree/main) and
  [`profile`](https://github.com/MikhailSvirukov/LAGraph/tree/profile) in the author's fork;
  these were previously named `svmk17/rpq-matrix-list` and
  `svmk17/rpq-matrix-list-profile`. Instrumented timings are not used in the tables.
  GraphBLAS commit:
  [`be04a0e42b4f074fac159ead9d5840880b2704cd`](https://github.com/DrTimothyAldenDavis/GraphBLAS/commit/be04a0e42b4f074fac159ead9d5840880b2704cd).

These are comparisons of complete implementation versions, not an isolated
ablation: intervening LAGraph changes and the GraphBLAS version also differ.
Both LAGraph versions use AUTO for the matrix products.

## Timing and aggregation

Every table cell lists **sum, arithmetic mean, median**, from top to bottom,
in **seconds**. Repeated measured observations are averaged per query first;
the three reported statistics are then computed over those per-query means.
They are not statistics over all raw repetitions pooled together.

The 08.12 report combines its Wikidata measurements with YAGO reruns from
`results-09-12/yago`, using the same baseline code versions. It uses up to three
available observations per query. For
PathFinder, run 1 of four recorded runs is excluded and runs 2–4 are retained.
The 13.12 Wikidata comparison uses three measured observations for each of the
same 574 queries. MDB and PathFinder measurements in its table are reused from
the earlier experiment, not newly measured on 13.12.

An explicit PathFinder timeout contributes **60 seconds** before per-query
averaging, consistently in both tables. The earlier analysis incorrectly charged
360 seconds; this was corrected for Wikidata and YAGO on 16.12.2026. Other engines'
legacy timeout substitutions remain 360 seconds. Existing successful-time caps
of 360 seconds are retained, and successful PathFinder measurements are unchanged.
Timeout substitutions are penalties, not successful execution times; timeout-heavy
cells must be read with their notes. **—** means no complete reported measurement
set is available.

For Wikidata/100,000, the corrected PathFinder sums are **73.509229 s** for
simple and **73.242835 s** for trails. Query 213 times out in both modes. For
YAGO/trails, correcting four timeout queries changes the PathFinder sum from
1553.201987 s to **353.201987 s**, with median **60.000000 s**.

## Without lazy matrix addition: 08.12.2026

Wikidata: 574 queries. YAGO2s: seven queries. Each cell is sum / mean / median in seconds.

| Dataset | Result limit | shortest<br>LAGraph | shortest<br>MDB | shortest<br>PathFinder | simple<br>LAGraph | simple<br>MDB | simple<br>PathFinder | trails<br>LAGraph | trails<br>MDB | trails<br>PathFinder |
|:---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **YAGO2s** | 100 000 | 1.896350<br>0.270907<br>0.208495 | 0.695064<br>0.099295<br>0.090796 | 1.690647<br>0.241521<br>0.259250 | 2.562712<br>0.366102<br>0.229545 | 825.336296<br>117.905185<br>49.660567[^baseline-1] | 156.571047<br>22.367292<br>21.486500 | 3.765528<br>0.537933<br>0.390546 | 1222.899941<br>174.699992<br>140.618000[^baseline-2] | 353.201987<br>50.457427<br>60.000000[^baseline-3] |
|  | 1 000 000 | 1.882118<br>0.268874<br>0.202171 | —<br>—<br>— | —<br>—<br>— | 5.215016<br>0.745002<br>0.230800 | —<br>—<br>— | —<br>—<br>— | 32.015412<br>4.573630<br>1.944159 | —<br>—<br>— | —<br>—<br>— |
| **Wikidata** | 100 000 | 725.417484<br>1.263794<br>0.008265 | 67.513887<br>0.117620<br>0.015322 | 37.659038<br>0.065608<br>0.008974 | 810.099971<br>1.411324<br>0.010536 | 182.154575<br>0.317342<br>0.021907 | 73.509229<br>0.128065<br>0.009329[^baseline-4] | 769.683913<br>1.340913<br>0.009017 | 188.221655<br>0.327912<br>0.021975 | 73.242835<br>0.127601<br>0.009227[^baseline-5] |
|  | 1 000 000 | 825.346088<br>1.437885<br>0.008682 | 232.033291<br>0.404239<br>0.015771 | —<br>—<br>— | 926.719196<br>1.614493<br>0.009331 | 450.198532<br>0.784318<br>0.021803 | —<br>—<br>— | —<br>—<br>— | 456.598123<br>0.795467<br>0.022071 | —<br>—<br>— |

[^baseline-1]: MDB/YAGO/simple, limit 100,000: five timeout observations among 20 available observations, involving queries 6 and 7. Each timeout is charged 360 s before averaging.
[^baseline-2]: **Provisional source value.** The provided Markdown reports 1222.899941 / 174.699992 / 140.618000 s for MDB/YAGO/trails. Its underlying CSV does not contain a complete measured pass; server-log notes distinguish four successful queries, two timeouts and query 7 interrupted by server shutdown. The Markdown value is retained here as supplied and is not presented as a fully reconstructed CSV aggregate.
[^baseline-3]: PathFinder/YAGO/trails: queries 1, 2, 5 and 6 time out. Each timeout is charged 60 s before averaging.
[^baseline-4]: PathFinder/Wikidata/simple: query 213 times out; each timeout is charged 60 s.
[^baseline-5]: PathFinder/Wikidata/trails: query 213 times out; each timeout is charged 60 s.

## With lazy matrix addition: 13.12.2026

Wikidata only, the same 574 queries and a global limit of 100,000 paths.
The old LAGraph column is repeated to show the change directly. Competitor
columns reuse their existing measurements with the corrected PathFinder timeout.
Each cell is sum / mean / median in seconds.

| Semantics | LAGraph 08.12 | LAGraph 13.12 | MDB | PathFinder |
|:---|---:|---:|---:|---:|
| shortest | 725.417484<br>1.263794<br>0.008265 | 341.442540<br>0.594848<br>0.008520 | 67.513887<br>0.117620<br>0.015322 | 37.659038<br>0.065608<br>0.008974 |
| simple | 810.099971<br>1.411324<br>0.010536 | 356.417466<br>0.620936<br>0.009911 | 182.154575<br>0.317342<br>0.021907 | 73.509229<br>0.128065<br>0.009329 |
| trails | 769.683913<br>1.340913<br>0.009017 | 379.778418<br>0.661635<br>0.007837 | 188.221655<br>0.327912<br>0.021975 | 73.242835<br>0.127601<br>0.009227 |

## Source reports and interpretation

The tables were prepared from the following directories relative to the local
experiment root:

```text
08.12.26/competitor-tables-574/report.md
08.12.26/competitor-tables-574/measurements.csv
08.12.26/competitor-tables-574/per_query_means.csv
08.12.26/competitor-tables-574/summary.csv
08.12.26/competitor-tables-574/manifest.json
13.12/competitor-tables-wikidata-100k/report.md
13.12/competitor-tables-wikidata-100k/manifest.json
```

The 08.12 derived PathFinder observations, summaries and report views were
updated together for the 60-second timeout convention; raw engine results and
server logs were not modified. The second report already uses this convention.
The provisional MDB/YAGO/trails Markdown cell is documented above rather than
silently inferred from incomplete CSV data.

Both report directories also contain `result_count_audit.csv`. They include
answer-count mismatches, especially for historical YAGO inputs, so execution-time
tables alone are not a correctness-equivalence claim. Dataset representation,
metafact availability, requested semantics and limits must be matched when
interpreting such differences. No new measurements were produced for missing
cells or for the lazy variant's YAGO/1,000,000 combinations.
