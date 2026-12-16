# Profile report columns

This reference describes `scripts/rpq_profile_report.py` in the `profile` branch.
The original 15.11.26 column guide is retained separately as a historical reference.

## Identity, units and missing values

Every table starts with `invocation`, `query`, `pass`, `warmup`, `pid`, `call`,
`complete`. `invocation` is the report's one-based occurrence number, so repeated
process IDs or appended runs remain distinguishable. `query` is the original query
identifier; `pass` is one-based; `warmup=1` marks a warmup. `pid/call` identify a
library invocation in schema 2; old dumps can leave them blank. `complete=1`
means a query end status was observed. It does not imply status=0, nor that all
possible paths were enumerated. A normal call may hit the answer limit.

Times ending in `_ms` are milliseconds. Memory ending in `_MiB` is bytes divided
by 1,048,576. Counts and lengths retain integer precision. Path lengths count
edges; a one-vertex path has length zero. Empty cells mean unrecorded/unavailable,
not zero. `first_answer_ms=-1` means no answer was observed.

`iteration` counts stage-1 iterations from one. `label` is the zero-based slot in
the query's relation arrays, not a Wikidata P number. `sample` counts reconstruction
snapshots. `elapsed_ms` is measured from the beginning of the whole API call.

## 01_queries.tsv and 20_failed_queries.tsv

One row per observed call. Table 20 keeps only incomplete calls or nonzero status.

| Column | Meaning |
|---|---|
| status | Final API return code; zero is success. This is not a process exit code. |
| paths | Final returned path count from query.end, after shortest filtering. |
| total_ms | Internal total API time recorded at query end. |
| stage1_ms | Matrix-traversal total from traverse.end. |
| stage2_ms | Reconstruction total from reconstruct.end. |
| iterations | Stage-1 iteration count recorded at traversal end. |

## 02_query_times.tsv

`total_ms`, `stage1_ms` and `stage2_ms` have the meanings above. `setup_ms` is
query.setup_end.total_ms; `cleanup_ms` is final query cleanup. `snapshot_ms` is
accumulated instrumentation snapshot time and `io_ms` is accumulated dump flushing
time. Snapshot and I/O costs already belong to the timed invocation: do not add
them to total_ms or assume subtracting them reproduces an uninstrumented run.

## 03, 13 and 16: operation times

`03_query_operations.tsv` groups by phase and operation over the call.
`13_iteration_operations.tsv` additionally groups by iteration.
`16_label_operations.tsv` groups by iteration and label.

`phase` is query (including setup), traverse or reconstruct; `operation` is the emitted event
name. `call_ms` measures the API call, `wait_ms` the subsequent profiling wait,
and `total_ms` their combined duration. Values are sums of observed operation
records in the group. Events having only total_ms leave other columns blank.
The group/phase total is not an extra operation and is not included here.

## 04, 14 and 17: matrix snapshots

The three tables use the same fields, grouped over the call, an iteration, or a
label within an iteration. `phase/event/matrix` identifies the observed matrix.
Current names include N, A, roots, frontier, H, C, next_frontier and Seen.

| Columns | Meaning |
|---|---|
| cells_peak, cells_last | Maximum/last number of stored matrix entries (nvals). |
| nonempty_peak | Maximum observed entries with a nonempty payload. |
| records_peak, records_last | Maximum/last payload records across entries. |
| records_per_cell_max | Maximum observed record count in any one entry. |
| matrix_peak_MiB, matrix_last_MiB | GraphBLAS matrix storage, excluding separately allocated payload blocks. |
| blocks_chain_max | Maximum block-chain length; meaningful mainly for legacy P. |
| reachable_blocks_peak, reachable_peak_MiB | Distinct blocks reachable from an observed matrix and their allocation size. |
| format_last | Storage orientation: 0 CSR, 1 CSC. |
| sparsity_last | 1 hypersparse, 2 sparse, 4 bitmap, 8 full. |

Matrix entries and predecessor records are different quantities. Separate peaks
may occur at different moments and must not be added as a simultaneous memory peak.

## 05_query_P_and_C.tsv: candidates and ownership

Legacy fields: `P_cells_final/P_triples_final` are the last P size,
`P_blocks_final/P_blocks_final_MiB` its owned payload blocks, and `P_chain_max`
the largest observed chain. These are blank for current matrix-list profiles.
`C_triples_peak` is the maximum observed C payload count; `temporary_pool_peak_MiB`
is the maximum temporary pool allocation, including unreachable intermediate work.

`new_triples/duplicate_triples` sum legacy per-iteration P counters.
`temporary_allocations`, `temporary_records_written` and `union_duplicates` sum
per-iteration allocation/write/reduction counters. A zero legacy counter in the
new branch does not mean that a missing P operation was executed at no cost.

Current matrix-list fields use the last `save_C` observation, never their sum:

| Columns | Meaning |
|---|---|
| saved_matrices | Number of retained immutable candidate matrices C_i. |
| saved_records, saved_blocks | Total retained predecessor records and allocated blocks. |
| saved_matrix_MiB | GraphBLAS storage of all retained C_i matrices. |
| saved_block_MiB | Their separately owned predecessor-block allocations. |
| matrix_list_MiB | Allocated array of matrix handles. |
| saved_slots, saved_unused_slots | Allocated predecessor capacity and capacity not occupied by records. |

## 06_reconstruction_work.tsv

All fields come from the final reconstruction snapshot. `pairs` counts processed
dependency/prefix pairs; `propagate_calls` counts propagation calls; `active_returns`
counts returns caused by already active propagation; `max_depth` is maximum
recursive propagation depth. `accepted` counts accepted extension steps, not final
answers. `reject_semantics`, `reject_length` and `reject_shortest` count rejected
extensions for those respective conditions. `activate_steps` counts active-path
activation work; `visit_inserts/visit_erases` count exact visited-set updates.

## 07_reconstruction_cache.tsv

`memo_cells/loaded_cells` describe allocated/prepared memo cells. `dependencies`
counts installed predecessor dependencies; `prefixes/prefix_max` count accumulated
prefix entries and their per-cell maximum. `memo_attempts/memo_duplicates` count
attempts to store a prefix and exact duplicates. `read_blocks/read_records` describe
predecessor payload traversal. These counters do not mean every final path was
cached independently.

Current matrix-list lookup counters:

| Columns | Meaning |
|---|---|
| matrix_lookups | Reads of a memo position across retained C_i, including absent entries. |
| record_attempts, record_unique, record_duplicates | Dependency-triple hash insert attempts, unique triples and rejected exact duplicates before installing dependencies. |
| record_probes | Comparisons with occupied hash-table slots. |
| record_rehashes, record_capacity_peak | Hash-table growth count and largest capacity. |
| record_clears, record_wrap_clears | Generation clears and full clears on generation wraparound. |

## 08_reconstruction_memory.tsv

Final accounted allocations: `memo_MiB` (memo cells and prefix indexes),
`dependency_MiB` (dependency links), `node_MiB` (persistent path-node blocks),
`result_MiB` (result storage), `output_index_MiB` (result deduplication index),
`visited_MiB` (active-path membership structures), `profile_buffer_MiB` (dump buffer),
and `record_table_MiB` (current dependency-triple table). These are not process RSS
and do not include graph/GraphBLAS allocations outside the counted structures.

## 09_reconstruction_times.tsv

Final accumulated `prepare_ms`, `join_ms`, `memo_ms` and `publish_ms` time memo
preparation, extension/join work, prefix storage and answer publication.
`first_answer_ms` is latency from the start of the entire API call to its first published answer, or -1. Matrix-list-specific
`matrix_lookup_ms`, `record_hash_ms` and `record_clear_ms` time candidate-cell reads,
dependency-triple hashing and table clears. Subtimes may overlap: do not assume
their sum exactly equals stage2_ms.

## 10_reconstruction_answers.tsv

`answers` is the reconstruction snapshot's current result count;
`answers_before_filter` counts previously published candidates. For shortest,
query.end.paths is the authoritative final count. `publish_attempts/publish_duplicates`
count publication attempts and duplicate results. `published_length_sum/max` describe
published path lengths. `count_limit=1` means the count limit stopped enumeration;
`targets` counts target configurations considered.

## 11 and 15: legacy P Bloom membership

Grouped over the call or iteration. `context` is front or merge; `checks` counts
membership checks; `bloom_negative` counts guaranteed absences; `bloom_false_positive`
counts possible hits rejected by exact lookup; `found` counts exact hits.
`blocks_searched/comparisons` count exact-search work. False-positive percentage
uses `checks-found` as denominator. Exact-lookup percentage uses
`checks-bloom_negative` divided by checks. An undefined ratio is blank.
Current matrix-list traversal has no P/Bloom membership operation.

## 12_iterations.tsv

`iteration_ms/snapshot_ms/cleanup_ms` are the iteration's observed timing fields.
`frontier_in/frontier_out` count configurations before/after expansion.
`P_before_triples/P_after_triples`, `added_triples/duplicate_triples`, and
`front_before_select/front_after_select` are legacy P/select measurements.
`C_triples` is the completed product's record count. New `Seen_cells` is the last
Seen size. `saved_matrices/saved_records/saved_matrix_MiB/saved_block_MiB` are the
last cumulative retained collection totals at this iteration. `retained_records`
counts records adopted this iteration; `freed_temp_MiB` counts its discarded
intermediate allocation bytes. Do not sum cumulative saved totals over iterations.

## 18 and 19: reconstruction samples

Rows retain their sample number, sample/final event and elapsed_ms coordinate.
Table 18 contains work/progress counters, including prefixes, published results
and memo duplicates. Table 19 contains the memory fields from table 08. Counters
are cumulative: use the final value or a difference between two snapshots, not
a sum across samples. Samples need not occur at uniform time intervals.

## all_* tables and diagnostics

One row per phase/event/metric at each grouping level, with `sum`, `max`, `last`
and `observations`. Text values have only last and observations. These tables
preserve all available fields, including new metrics absent from compact tables.
Sums are provided for inspection; only operation durations and independent work
increments should be added. Statuses, sizes, saved totals and reconstruction
counters must not be summed indiscriminately.

`manifest.json` records source, table counts, warnings and measured-call statistics.
`warnings.txt` records skipped malformed/truncated input rows. README.md explains
navigation and the limitations of a report built from only one internal dump.
