# Experiments

## Data

- **Wikidata:** [raw N-Triples dump](https://figshare.com/s/50b7544ad6b1f51de060),
  574 selected queries from the [MDB Path Query Challenge](https://github.com/MillenniumDB/path-query-challenge)
  ([paper](https://ceur-ws.org/Vol-3409/paper13.pdf)). The comparison excludes
  IDs 67 and 214 from the 576 prepared queries.
- **YAGO2s:** [raw data](https://yago-knowledge.org/downloads/yago-2s)
  ([Simple Turtle](https://yago-knowledge.org/data/yago2s/yago-2.5.3-turtle-simple.7z),
  [Full Turtle](https://yago-knowledge.org/data/yago2s/yago-2.5.3-turtle.7z));
  seven [queries](https://github.com/SparseLinearAlgebra/la-rpq/blob/main/Datasets/Yago-2S/sparql-queries.txt).
  Full Turtle includes the metafacts required by hasSuccessor/hasPredecessor.

## Machine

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

## Variants

- **Eager accumulation:** update predecessor matrix P during traversal.
  [Algorithm and pseudocode: PR #2](https://github.com/MikhailSvirukov/LAGraph/pull/2#pseudocode).
  Measured LAGraph commit: [8cc23958](https://github.com/MikhailSvirukov/LAGraph/commit/8cc239584d6cc52d55bcfce8d2bdac9f964cb1b2).
- **Lazy matrix addition:** retain candidate matrices C_i and Boolean Seen;
  combine predecessor information during reconstruction.
  [Algorithm and pseudocode: PR #3](https://github.com/MikhailSvirukov/LAGraph/pull/3#pseudocode).
  Measured LAGraph commit: [89f98adf](https://github.com/MikhailSvirukov/LAGraph/commit/89f98adf827a7778e8be9cab671f270f729c65e6).
  Maintained branches: [main](https://github.com/MikhailSvirukov/LAGraph/tree/main)
  and [profile](https://github.com/MikhailSvirukov/LAGraph/tree/profile).

GraphBLAS also differs: [17990085](https://github.com/DrTimothyAldenDavis/GraphBLAS/commit/17990085aee002c4e318462eafc71a2cad03ce70)
for eager accumulation and [be04a0e4](https://github.com/DrTimothyAldenDavis/GraphBLAS/commit/be04a0e42b4f074fac159ead9d5840880b2704cd)
for lazy addition. These are complete-version comparisons, not an isolated ablation.

## Results

Global limit: **100,000 paths**. LAGraph uses Release builds, one warmup, three
measured passes and a maximum length of 60,000 edges. `simple` means `ALL ACYCLIC`;
`shortest` means `ALL SHORTEST WALKS`. Instrumented timings are excluded.

Each cell lists **sum / mean / median**, in **seconds**, after averaging repeated
measurements per query. PathFinder uses runs 2–4; its timeouts count as 60 s.
Other timeout penalties and existing successful-time caps remain 360 s.
MDB and PathFinder values are reused for both variants.

### Eager accumulation

| Dataset | shortest<br>LAGraph | shortest<br>MDB | shortest<br>PathFinder | simple<br>LAGraph | simple<br>MDB | simple<br>PathFinder | trails<br>LAGraph | trails<br>MDB | trails<br>PathFinder |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **YAGO2s** | 1.896350<br>0.270907<br>0.208495 | 0.695064<br>0.099295<br>0.090796 | 1.690647<br>0.241521<br>0.259250 | 2.562712<br>0.366102<br>0.229545 | 825.336296<br>117.905185<br>49.660567[^mdb-yago-simple] | 156.571047<br>22.367292<br>21.486500 | 3.765528<br>0.537933<br>0.390546 | 1222.899941<br>174.699992<br>140.618000[^mdb-yago-trails] | 353.201987<br>50.457427<br>60.000000[^pf-yago-trails] |
| **Wikidata** | 725.417484<br>1.263794<br>0.008265 | 67.513887<br>0.117620<br>0.015322 | 37.659038<br>0.065608<br>0.008974 | 810.099971<br>1.411324<br>0.010536 | 182.154575<br>0.317342<br>0.021907 | 73.509229<br>0.128065<br>0.009329[^pf-wiki] | 769.683913<br>1.340913<br>0.009017 | 188.221655<br>0.327912<br>0.021975 | 73.242835<br>0.127601<br>0.009227[^pf-wiki] |

### Lazy matrix addition — Wikidata

| Semantics | Eager | Lazy | MDB | PathFinder |
|:---|---:|---:|---:|---:|
| shortest | 725.417484<br>1.263794<br>0.008265 | 341.442540<br>0.594848<br>0.008520 | 67.513887<br>0.117620<br>0.015322 | 37.659038<br>0.065608<br>0.008974 |
| simple | 810.099971<br>1.411324<br>0.010536 | 356.417466<br>0.620936<br>0.009911 | 182.154575<br>0.317342<br>0.021907 | 73.509229<br>0.128065<br>0.009329[^pf-wiki] |
| trails | 769.683913<br>1.340913<br>0.009017 | 379.778418<br>0.661635<br>0.007837 | 188.221655<br>0.327912<br>0.021975 | 73.242835<br>0.127601<br>0.009227[^pf-wiki] |

### Lazy matrix addition — YAGO2s

| Semantics | Eager | Lazy | MDB | PathFinder |
|:---|---:|---:|---:|---:|
| shortest | 1.896350<br>0.270907<br>0.208495 | 0.737726<br>0.105389<br>0.102347 | 0.695064<br>0.099295<br>0.090796 | 1.690647<br>0.241521<br>0.259250 |
| simple | 2.562712<br>0.366102<br>0.229545 | 1.536406<br>0.219487<br>0.117158 | 825.336296<br>117.905185<br>49.660567[^mdb-yago-simple] | 156.571047<br>22.367292<br>21.486500 |
| trails | 3.765528<br>0.537933<br>0.390546 | 2.918899<br>0.416986<br>0.228903 | 1222.899941<br>174.699992<br>140.618000[^mdb-yago-trails] | 353.201987<br>50.457427<br>60.000000[^pf-yago-trails] |

[^mdb-yago-simple]: MDB/YAGO/simple: five timeout observations, involving queries 6 and 7; each counts as 360 s.
[^mdb-yago-trails]: Value retained from the previous report; no complete measured CSV pass is available for this cell.
[^pf-yago-trails]: PathFinder/YAGO/trails: queries 1, 2, 5 and 6 time out; each counts as 60 s.
[^pf-wiki]: PathFinder/Wikidata: query 213 times out in simple and trails; each counts as 60 s.

Source audits include answer-count differences, especially for YAGO; these tables
summarize execution time rather than establish answer equivalence.
