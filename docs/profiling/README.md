# Readable RPQ profiling reports

Available only in the `profile` branch. The script consumes one raw internal
`profile-results.tsv`, using Python 3.10+ and the standard library. The output
structure follows the small numbered tables used in the 15.11.26 analysis.

```bash
python3 scripts/rpq_profile_report.py /data/run/profile-results.tsv \
  --output /data/run-readable
```

The destination must be new. No graph is read, no algorithm or database is run,
and no charts are generated. Both schema 2 (pid/call columns) and older seven-column
dumps are accepted. Input is processed one invocation at a time; large dumps need
space for the long-form tables as well as the compact ones.

Start with generated README.md and 01_queries.tsv. Then inspect operation times
in 03, matrices in 04, candidate storage in 05, reconstruction in 06–10, per-iteration
and per-label work in 12–17, and progress samples in 18–19. The complete file/column
reference is [COLUMNS.md](COLUMNS.md).

The current first phase retains C_i matrices and Boolean Seen. It does not merge
into historical P or perform its Bloom membership checks. Table 05 includes both
legacy fields and the current saved_matrices/saved_records/storage totals; do not
interpret blank P fields or zero compatibility counters as failed instrumentation.
Table 07 includes matrix_lookups and the dependency hash-table counters; table 09
includes lookup/hash/clear time. Unknown metrics remain in all_* files.

The generator preserves integer precision with Decimal arithmetic. Per-operation
and per-iteration work is summed; cumulative reconstruction and saved-collection
state use their final/last observation. Memory fields are peaks or last observations,
not sums. The measured-call total/median/mean in README excludes warmups, failed
calls and calls without an end time. It covers only invocations found in the dump.

Incomplete final records and malformed rows are skipped with a warning. A missing
query end status makes the call incomplete. A final reconstruction snapshot may
exist even if the later query end record is missing. Blank cells mean unavailable;
zero means an observed zero. The report never substitutes zero for missing work.

A single dump cannot establish which scheduled queries have no profile, their
external wall time or process RSS. Therefore the historical supplemental 21–23
coverage/RSS/external-result tables are not produced from this input alone.
Do not compare this report's total with a complete results.tsv unless their
invocation sets and warmup policies match.

The original historical instructions are copied unchanged under
[reference-15.11.26](reference-15.11.26/SOURCE.md). They describe another algorithm
version and its actual runs; the current guide takes precedence for new output.
