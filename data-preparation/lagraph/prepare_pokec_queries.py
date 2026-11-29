#!/usr/bin/env python3
"""Compile the 330 PathFinder Pokec queries using an actual LAGraph vertex map."""
import argparse
import json
from pathlib import Path
from argparse import Namespace
import tempfile
from pokec_workload import DEFAULT_SOURCE,read_workload,sparql
from prepare_queries import convert


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',nargs='?',type=Path,default=DEFAULT_SOURCE)
    parser.add_argument('--vertices',required=True,type=Path)
    parser.add_argument('--edges',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--label',default='friend',help='label used by convert_pokec.py (default: friend)')
    parser.add_argument('--skip-missing',action='store_true')
    args=parser.parse_args()
    try:
        rows=read_workload(args.source)
        with tempfile.TemporaryDirectory(prefix='pokec-query-source-') as directory:
            source=Path(directory)/'pokec.tsv'
            source.write_text(''.join(f"{r['id']},{sparql(r,args.label)}\n" for r in rows))
            report=convert(Namespace(queries=source,vertices=args.vertices,edges=args.edges,
                output=args.output,local_names=False,skip_missing=args.skip_missing))
        # The intermediate file has gone; report the reproducible upstream input.
        report.update(input=str(args.source.resolve()),label=args.label)
        (args.output/'summary.json').write_text(json.dumps(report,indent=2)+'\n')
    except (OSError,ValueError) as error:
        parser.exit(1,f'conversion: {error}\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':
    main()
