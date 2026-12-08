# Query files for the previous imports

These are byte-for-byte copies of the MillenniumDB and PathFinder query files
before the readable named-node format was introduced. They preserve the old
hexadecimal relationship types, full URI properties and/or dense `V...` nodes.
Pokec's MillenniumDB files retain the separate `P...` / `Knows` import scheme.

Use them only with the corresponding previous database import. They do not
match a graph exported with `"naming": "quad-local-names-v2"`.

The current query folders outside `legacy-import` target the new graph export:
`Q...` and `P...` for Wikidata, local names and readable types for YAGO,
`N_<original-number>` and `friend` for Pokec. Query IDs, expressions, semantic
selectors, return clauses and limits have been preserved.
