# RPQ path benchmarks

Benchmark for the `LAGraph_2RpqPath_*` API, with a standalone C driver.
GraphBLAS and LAGraph are submodules pinned to commits.
Requires Git, CMake 3.23+, a C11 compiler and Python 3.9+.

## Build and run

```bash
git submodule update --init --recursive
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --target rpq_paths_benchmark --parallel 4
python3 scripts/rpq_paths_bench.py /path/to/queries /path/to/matrices \
  --semantics trails --warmup 1 --iterations 5 --output results/trails
```

The first argument accepts either a batch directory with numbered query
subfolders, or one query folder containing `meta.txt` and its NFA label
matrices. A single query folder may have any name. For example:

```bash
python3 scripts/rpq_paths_bench.py /path/to/queries/1 /path/to/matrices \
  --semantics trails --warmup 1 --iterations 5 --output results/query-1
```

Only queries with **exactly one fixed endpoint** are run: `source > 0,
destination = 0` or `source = 0, destination > 0` in `meta.txt`. Queries with
both endpoints zero (`any-any`) or both positive (`constant-constant`) are
silently skipped in Python before verification or driver startup. No log or
report records are created for them. If all queries are skipped, the command
succeeds without launching the driver or creating output files. Malformed
endpoint fields remain subject to normal validation/error handling. The C
driver also rejects both unsupported modes when invoked directly, rather
than ignoring the destination or running an any-any query.

The second argument accepts a graph matrix directory, individual numeric
matrix files, or `label=/path/to/matrix` mappings. A matrix directory is scanned
for positive numeric `.txt`, `.mtx`, and `.mat` filenames.

`--semantics`: `all`, `simple`, `trails`, or `shortest`.
`--build-dir` selects the build directory (default: this repository's `build`).
Results always appear on stdout as each measured query finishes.
`--output` additionally saves the same rows to `results.tsv`, redirects errors
to `errors.log`, and writes `run.json` with the command, dependency commits,
build configuration and exit status. Existing files are replaced. Without
`--output`, errors go to stderr.
Add `--process` to print initialization, each matrix's loading stages and the
active query to stderr, flushing every message immediately. With `--output`,
C driver diagnostics also appear in the terminal and are saved to `errors.log`.
Rebuild the C driver after updating to use these loading diagnostics.

`results.tsv` contains three tab-separated columns:

```text
query   time_seconds   paths
1       0.001234567    42
2       0.000456789    3
```

Each successful measured query invocation writes and flushes one row immediately,
before the next query starts. Times are individual measurements in seconds,
not averages. With `--iterations 5`, each query produces five rows in pass order.
Warmup passes finish first and produce no result rows. Completed rows remain
available if a later query fails or the process is interrupted. Use
`tail -f results/trails/results.tsv` to watch results during a run.

Only the
public algorithm call is timed, including its workspace setup and path
reconstruction. File reading, explicit transposition and freeing returned paths
are outside the timer. Graph matrices are loaded once; their transposes are
materialized on first use and reused across queries and passes. Each invocation
reloads its NFA. For single-destination queries, the driver transposes the NFA,
swaps its initial/accepting states and uses the destination as the source.
Backward labels select the opposite graph matrix. The algorithm always receives
prepared directions and uses GraphBLAS AUTO for both matrix products. Returned paths follow
those directions; the benchmark exports counts only. Failed invocations
produce no result row and cause a nonzero exit status; other queries
continue. Set `LAGRAPH_RPQ_TRACE=1` to log the active query and pass.

Add `--verify` to check input files and repeated path counts in Python.
Verification is disabled by default; the C algorithm assumes valid inputs.

## Memory sampling (Linux)

Add `--memory --output <directory>` to sample the C driver's resident memory
(RSS) and virtual address space in a separate Python monitor process. Sampling
defaults to every 20 ms; `--memory-interval-ms` accepts a positive finite value:

```bash
python3 scripts/rpq_paths_bench.py /path/to/queries /path/to/matrices \
  --semantics trails --warmup 1 --iterations 5 \
  --memory --memory-interval-ms 20 --output results/trails
```

The graph remains loaded once in a single C process for the entire batch.
The monitor reads `VmRSS` and `VmSize` from `/proc/<driver-pid>/status`, converts
them to bytes, and uses the driver's existing stderr progress markers to delimit
each algorithm call. No C source or algorithm changes are needed. The driver
must support the current `RPQ_BENCH_PROCESS` markers; missing markers cause a
profiling error instead of a successful empty report. Memory mode enables those
markers automatically and saves them in `errors.log`; add `--process` to also
show them in the terminal. `results.tsv` and stdout keep their existing format.

Three additional files are written, replacing existing files of the same names:

- `memory.tsv`: one row per invocation, including warmups and repeated passes.
  Columns are `query`, `phase`, `pass`, `status`, `info`, `start_ns`, `end_ns`,
  `samples`, `rss_min_bytes`, `rss_max_bytes`, `vms_min_bytes`, `vms_max_bytes`.
  `info` is the algorithm's return code. Status is `ok`, `algorithm_error`,
  `not_started` (no algorithm start observed), or `incomplete` (no return observed).
  Missing boundaries/codes and extrema without samples are empty, not zero.
  Rows are flushed when the algorithm returns, a new query starts, or the
  monitor exits, including normal failure and interrupt cleanup.
- `memory_samples.tsv`: raw `timestamp_ns`, `rss_bytes`, `vms_bytes` samples
  throughout the driver's lifetime, including loading and cleanup.
- `memory_events.tsv`: `timestamp_ns`, `event`, `query`, `phase`, `pass`, `info`
  for received `query_begin`, `algorithm_begin`, and `algorithm_end` markers.

All timestamps use the monitor's monotonic clock in nanoseconds. Summary
extrema use only samples between the received algorithm start and end markers;
loading the query's NFA and freeing results are outside that interval. Sampling
settings, scope, and filenames are also recorded in `run.json`.

These are **sampled extrema**, not guaranteed peaks. Scheduler delays can make
the actual interval longer; missed ticks are skipped. A query shorter than the
interval can have zero samples. Marker receipt is asynchronous, so attribution
near a boundary is approximate. RSS accounting in `/proc` is itself approximate.
Both metrics describe the whole driver process, including the graph, libraries,
and allocations retained from earlier queries; they do not isolate allocations
made by one query. Virtual address space is not physical RAM usage. Monitoring
and progress output add overhead. The monitor's own memory is excluded.

## Internal algorithm profiling and JIT diagnostics

This branch profiles immutable candidate matrices, Boolean Seen and early dependency deduplication.
It collects operation timings, predecessor/allocation counters,
structure sizes and reconstruction statistics directly inside LAGraph's C algorithm.
With `--output DIR`, the Python launcher automatically enables the C driver's
`--profile DIR/profile-results.tsv` and saves JIT compiler diagnostics to
`DIR/jit-errors.log`. External `--memory` sampling supplements the internal profile.

Warmups and measured calls share the profile stream; PID/call/query/pass/warmup
fields distinguish invocations. A new run resets the file. If the launcher resumes
after a failed process, later attempts append without discarding earlier samples.
Profiling errors produce a nonzero exit status, rather than a successful empty log.

```sh
python3 scripts/rpq_paths_bench.py QUERIES MATRICES --semantics shortest \
    --jit-cache /mnt/big-disk/graphblas-jit --output results/wiki-shortest
python3 LAGraph/experimental/benchmark/rpq_profile.py \
    results/wiki-shortest/profile-results.tsv > results/wiki-shortest/profile-summary.tsv
```

The `LAGraph` gitlink and `.gitmodules` identify the matching profiling version.
See [profiling details](LAGraph/experimental/benchmark/rpq_profile.md).
Profiling adds synchronization, scanning and I/O overhead inside the timed API call;
use the matching ordinary branch for uninstrumented performance measurements.
The current reconstruction limits and restart behavior remain available.

GraphBLAS is pinned to upstream commit
[`be04a0e42b4f074fac159ead9d5840880b2704cd`](https://github.com/DrTimothyAldenDavis/GraphBLAS/commit/be04a0e42b4f074fac159ead9d5840880b2704cd).
A fork is not required. The C driver accepts `--profile FILE`, `--jit-error-log FILE`
and `--jit-cache DIR` before the semantics argument. The JIT cache option also
works without `--output`; Python creates its directory and records it in run.json.

### Per-query reconstruction limits

Use `--max-path-count 100000` and `--max-path-length 60000` to set the
maximum distinct answers per invocation and the inclusive path length in edges.
The count is shared by all sources and destinations. Length zero is allowed;
the count must be positive. These bounds affect reconstruction, not matrix
traversal. For shortest paths, the count bound precedes final filtering.
Both options are also accepted by the C driver before its positional arguments.

### Continuing after a driver crash

Python automatically starts a new driver after a fatal signal during a query
(including SIGKILL and SIGSEGV), then continues with the next invocation.
Normal batches still load the graph once. After a crash the graph and prepared
transposes are loaded again; completed warmup or measured calls are not repeated.
A failed invocation is skipped, while later scheduled repetitions of the same
query are still attempted. Existing results, verification samples, JIT logs and
memory reports are retained. The results table has only one header.

With `--output`, `failures.tsv` records the zero-based invocation number, query,
phase, one-based pass, failure status, process exit code and API error code
(when available). `run.json` includes an `attempts` list with resume positions
and exit codes. The overall exit code stays nonzero if any attempt failed,
even when subsequent queries complete. SIGKILL is reported as `sigkill`,
not confirmed OOM: the signal alone cannot establish its cause.

The C driver journals each invocation before reading the query and after
flushing its result, outside algorithm timing. Python uses the journal rather
than buffered progress output to resume. An already emitted row is retained
even if the driver dies just before its completion record. On restart, a new
process has cold in-memory caches; the original remaining warmup/measurement
schedule is preserved rather than adding extra warmups.

SIGINT/SIGTERM cancel the run. A crash during initialization or graph loading
is not retried. Recovery requires the Python launcher to survive; it cannot
recover when the whole job is killed. API errors such as `GrB_OUT_OF_MEMORY`
continue through the existing C loop and are also recorded in `failures.tsv`.
Rebuild the C driver after updating: recovery requires its new journal support.


## Dataset preparation scripts

[`data-preparation/README.md`](data-preparation/README.md) is the entry point
for all Wikidata, YAGO2s and Pokec conversion and query preparation tools.
The directory includes the original 330-query PathFinder Pokec workload,
its LAGraph adapter and native query files for all three comparison engines.

[`data-preparation/lagraph/README.md`](data-preparation/lagraph/README.md) describes raw Wikidata,
YAGO2s and Pokec conversion to one-based LAGraph matrices, exact duplicate
removal, entity/forward-label filtering, isolated vertex preservation and query
automaton preparation. The Wikidata converter retains parallel parsing and
checkpoint restart; no FLPQ output is generated by these tools.

[`data-preparation/competitors/README.md`](data-preparation/competitors/README.md) describes the
MillenniumDB 1.0.0, PathFinder and FalkorDB exporters, `--validate`, and the
bundled Wiki/YAGO/Pokec query files with separate semantics and `LIMIT 100000`.


Graph relations whose IDs are listed in a dataset's `format.json` under
`omitted_empty_label_ids` need no physical matrix file. The C driver represents
absent labels as empty relations before algorithm timing, retaining nullable
path semantics. `--verify` permits only explicitly declared empty omissions.
Rebuild the driver after updating to use this support.
