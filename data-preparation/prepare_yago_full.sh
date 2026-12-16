#!/usr/bin/env bash
# Full YAGO2s pipeline from an already extracted TTL file to a new MDB database.
set -euo pipefail

usage() {
    echo "Usage: bash $0 INPUT_FULL_TURTLE OUTPUT_DIRECTORY [MDB_BINARY]"
    echo "OUTPUT_DIRECTORY must be new. MDB_BINARY defaults to mdb from PATH."
}

echo '[1/5] Converting Full Turtle to LAGraph matrices'
python3 data-preparation/lagraph/convert_yago.py \
   yago-full-source/yago-2.5.3-turtle.ttl   \
   --output yago-lagraph --work-dir yago-full-work \
   --batch-size 50000 --cache-mb 2048 \

echo '[2/5] Preparing all seven LAGraph queries'
python3 data-preparation/lagraph/prepare_queries.py \
    data-preparation/competitors/sources/yago.tsv \
    --vertices yago-lagraph/vertices.txt \
    --edges yago-lagraph/edges.txt \
    --output yago-mm

echo '[3/5] Exporting readable Quad Model names and validating the export'
python3 data-preparation/competitors/lagraph_to_millenniumdb.py \
    yago-lagraph/graph yago-mdb-export --validate

mv yago-lagraph/vertices.txt yago-lagraph/graph
mv yago-lagraph/edges.txt yago-lagraph/graph

./run-yago

cd ../la-rpq/Databases/MillenniumDB/

echo '[5/5] Importing into a new MillenniumDB database'
MillenniumDB/build/Release/bin/mdb import ../../../rpq-bench/yago-mdb-export/graph.qm yago-mdb

./run-wiki
./run-yago