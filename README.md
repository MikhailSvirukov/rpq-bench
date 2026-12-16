# RPQ path benchmarks

Benchmarks for LAGraph's matrix-based regular path enumeration algorithm.
The algorithm first retains immutable candidate matrices `C_i` and a Boolean
`Seen` matrix, then reconstructs paths from their predecessor records.

| Branch | Algorithm | Intended use |
|---|---|---|
| `main` | Matrix-list implementation without internal instrumentation | Performance measurements |
| `profile` | The corresponding matrix-list implementation with internal metrics | Understanding operation costs and data structures |

Each branch pins its matching LAGraph commit and the same upstream GraphBLAS
commit, `be04a0e42b4f074fac159ead9d5840880b2704cd`. Use the committed submodule
versions for reproducible runs; `.gitmodules` branch names are tracking hints.

## Experiment results

[EXPERIMENTS.md](EXPERIMENTS.md) records dataset/workload sources, machine
specification placeholders, exact implementation versions, aggregation rules,
and the comparisons without and with lazy matrix addition.

## Build

Requirements: Git, CMake 3.23+, a C11 compiler and Python 3.10+ for preparation tools.
Run from the repository root:

```bash
git submodule update --init --recursive
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
  -DSUITESPARSE_USE_CUDA=OFF -DGRAPHBLAS_USE_CUDA=OFF
cmake --build build --target rpq_paths_benchmark --parallel 4
```

This selects a CPU build. GraphBLAS CPU JIT remains available. The upstream
GraphBLAS includes the indexed SAXPY and select/JIT fixes; no fork is needed.
When switching between `main` and `profile`, update submodules and reconfigure
before rebuilding. Separate build directories can be selected with `--build-dir`.

## Inputs

The query input is one folder containing `meta.txt`, or a parent directory
of numbered query folders:

```text
queries/
  1/
    meta.txt
    31.txt
    -279.txt
    raw.txt
  2/
    meta.txt
    279.txt
    raw.txt
```

`meta.txt` contains, in order:

1. Source and destination graph IDs. Zero denotes a free endpoint.
2. Initial-state count followed by the initial state IDs.
3. Accepting-state count followed by the accepting state IDs.
4. Label count followed by signed label IDs.

Graph vertices, matrix coordinates and automaton states are one-based in these
files. `<label>.txt` holds the automaton's Boolean Matrix Market transitions;
a negative label denotes inverse traversal. `raw.txt` is an optional readable
copy of the query. These automaton matrices are separate from graph matrices.

Only queries with exactly one fixed endpoint are run. Any-any and constant-constant
queries are skipped before starting the driver. Source and label IDs must match
the maps of the supplied graph. Graph input accepts a matrix directory, individual
numeric `.txt`/`.mtx`/`.mat` files, or `label=/path/to/matrix` arguments. Relations
explicitly declared empty in `format.json` need no physical matrix file.

## Run

```bash
python3 scripts/rpq_paths_bench.py /data/queries /data/graph \
  --semantics trails --warmup 1 --iterations 3 \
  --max-path-count 100000 --max-path-length 60000 \
  --jit-cache /data/graphblas-jit --output results/trails
```

Semantics are `simple` (no repeated vertex), `trails` (no repeated physical
edge), `shortest` (all shortest matching paths per endpoint pair), or `all`
(walks). Count and inclusive edge-length bounds control reconstruction.
They do not stop the preceding matrix traversal. For shortest, the count bound
is applied before the final shortest-result filtering.

The graph is loaded once for a normal batch. Required transposes are built
explicitly and cached. For a single-destination query, the driver reverses
the graph/automaton directions and swaps initial/accepting states so the
algorithm receives a prepared single-source problem. Both products use AUTO.

The timer surrounds the public algorithm call, including its workspace and
reconstruction. File reading, preparation of transposes, and freeing returned
paths happen outside it. Warmup passes precede measured passes. Results are
flushed after each successful measured invocation:

```text
query   time_seconds   paths
1       0.001234567    42
```

With `--output DIR`, the launcher saves `results.tsv`, `errors.log`, `run.json`,
`jit-errors.log`, and failure information when applicable. Individual result
times are seconds. Existing output files are reset for a new run.
`run.json` records the command, pinned dependency commits and driver attempts.

Useful options:

- `--process`: show loading and query progress, including when output is saved.
- `--verify`: verify prepared input and repeated answer counts.
- `--jit-cache DIR`: select/create the GraphBLAS JIT cache directory.
- `--build-dir DIR`: select another compiled driver.
- `--memory --memory-interval-ms 20`: sample process RSS/virtual memory on Linux;
  requires `--output` and writes `memory.tsv`, `memory_samples.tsv`, and
  `memory_events.tsv`. These are whole-process sampled measurements.

## Failure recovery

The launcher journals invocations and restarts the C driver after a fatal signal
during query processing, skipping the failed invocation and continuing with the
next. Graph loading is repeated after a restart. Completed rows and profile/log
files are retained, and later scheduled repetitions are still attempted.
`failures.tsv` records failures; `run.json` records attempts. SIGKILL is reported
as `sigkill`, since that signal alone does not prove OOM. API errors are recorded
and the C loop continues. The overall exit status remains nonzero after a failure.

SIGINT/SIGTERM cancel the run. Failures during graph loading are not retried.
Recovery requires the Python launcher to survive; it cannot recover a killed
whole job. Profiled restarts append to the existing internal dump.

## Graph and query preparation

[data-preparation/README.md](data-preparation/README.md) documents Wikidata and
YAGO preparation. Raw converters preserve isolates, loops and reciprocal edges,
apply namespace/forward-label filters and remove exact duplicates.
Prepared LAGraph matrices/maps can be exported to one named-node `graph.qm`
accepted by both MillenniumDB and PathFinder. The common MQL files cover
acyclic, trails and shortest semantics at limits 100,000 and 1,000,000.
PathFinder launcher triples are supplied separately without a semantic or limit.

See [the exporter and query guide](data-preparation/competitors/README.md).
Normal identifiers are short names such as `Q111`, `P31`, `Argentina`, and
`livesIn`; URI properties and opaque full-URI hex types are not emitted.

## Internal profiling and readable reports

This is the `profile` branch. With `--output DIR`, the launcher automatically
writes internal events to `DIR/profile-results.tsv`. Warmups, measured passes
and restarted processes share the file; metadata identifies each invocation.
The dump records operation times, matrix/block sizes, the retained matrix
collection, Seen, reconstruction, and dependency-table counters.

Convert one dump into a new directory of small TSV tables:

```bash
python3 scripts/rpq_profile_report.py results/trails/profile-results.tsv \
  --output results/trails-readable
```

No graph, query maps, database or extra results file is required. Start with the
report's `README.md` and `01_queries.tsv`. Tables 03–05 cover matrix operations
and storage; 06–10 cover reconstruction; 12–17 cover iterations and labels;
18–19 show progress; 20 lists failed or unfinished calls. `all_*` tables preserve
every observed metric in long form. Current matrix-list counters are included
alongside legacy fields, which remain blank when unrecorded.

See [the report guide](docs/profiling/README.md) and
[column definitions](docs/profiling/COLUMNS.md). Original instructions from the
15.11.26 reports are preserved under `docs/profiling/reference-15.11.26/`.

Report times are milliseconds; sizes labelled MiB use 1,048,576 bytes. Missing
measurements remain blank. Final reconstruction counters are cumulative and
are never summed across samples. Malformed/truncated records are reported in
`warnings.txt`. A single dump cannot establish missing scheduled queries or
external RSS/benchmark results, so those historical supplemental tables are not
invented. Profiling adds synchronization, scanning, clocks and I/O inside the
measured call. Compare performance using the matching `main` branch.

The lower-level aggregator remains available in the LAGraph submodule:

```bash
python3 LAGraph/experimental/benchmark/rpq_profile.py \
  results/trails/profile-results.tsv --all --by iteration > iterations-long.tsv
```
