#!/usr/bin/env python3
"""Prepare a Wikidata Q--direct-P-->Q graph for LAGraph.

Input is N-Triples (one complete triple per line), plain/gzip/bzip2/xz.
Original Q vertices are collected BEFORE filtering triples, preserving isolates.
SQLite stores exact vertices and triples on disk; no probabilistic deduplication
or in-memory table of all vertices is used. See README.md for filtering and restart details.
"""
from __future__ import annotations

import argparse
import bz2
import contextlib
from collections import deque
from concurrent.futures import ProcessPoolExecutor
import itertools
import multiprocessing
import math
import threading
import time
import gzip
import json
import lzma
import pathlib
import re
import shutil
import sqlite3
import sys
import tempfile
from typing import TextIO

ENTITY_PREFIX = 'http://www.wikidata.org/entity/'
DIRECT_PREFIX = 'http://www.wikidata.org/prop/direct/'
Q_IRI = re.compile(re.escape(ENTITY_PREFIX) + r'Q([1-9][0-9]*)\Z')
P_IRI = re.compile(re.escape(DIRECT_PREFIX) + r'P([1-9][0-9]*)\Z')
REVERSE_NAME = re.compile(r'(?:P[1-9][0-9]*_(?:r|rev|reverse|bar)|(?:rev|reverse|bar)_P[1-9][0-9]*)\Z')
HEADER = '%%MatrixMarket matrix coordinate pattern general\n%%GraphBLAS type bool\n'
# Literals are parsed as opaque RDF terms, not split on whitespace, '.' or '#'.
_IRI = r'<(?:[^<>"{}|`\\\x00-\x20]|\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8})*>'
_BNODE = r'_:[A-Za-z0-9_][^\s]*'
_LITERAL = r'"(?:[^"\\\r\n]|\\[tbnrf"\x27\\]|\\u[0-9A-Fa-f]{4}|\\U[0-9A-Fa-f]{8})*"(?:@[A-Za-z]+(?:-[A-Za-z0-9]+)*|\^\^' + _IRI + r')?'
_TRIPLE = re.compile(r'^\s*(?P<s>' + _IRI + '|' + _BNODE + r')\s+'
    r'(?P<p>[\^%]?' + _IRI + r')\s+(?P<o>' + _IRI + '|' + _BNODE + '|' + _LITERAL + r')\s*\.\s*(?:#.*)?$')
_ESCAPE = re.compile(r'\\(?:u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8}))')


def iri_value(term: str) -> str | None:
    if not term.startswith('<'):
        return None
    def decode(match):
        value = int(match[1] or match[2], 16)
        if value > 0x10ffff or 0xd800 <= value <= 0xdfff:
            raise ValueError('invalid Unicode code point in IRI')
        return chr(value)
    return _ESCAPE.sub(decode, term[1:-1])


def parse_triple(line: str) -> tuple[str | None, str, str | None, bool]:
    match = _TRIPLE.fullmatch(line.rstrip('\r\n'))
    if match is None:
        raise ValueError('expected one complete N-Triples triple per line')
    predicate = match['p']
    inverse = predicate.startswith(('^', '%'))
    if inverse:
        predicate = predicate[1:]
    return iri_value(match['s']), iri_value(predicate), iri_value(match['o']), inverse


def q_number(iri: str | None) -> int | None:
    match = Q_IRI.fullmatch(iri) if iri is not None else None
    if match is None:
        return None
    value = int(match[1])
    if value > 2**63 - 1:
        raise ValueError('Q number exceeds the supported signed 64-bit range')
    return value


def is_reverse(predicate: str, marker: bool) -> bool:
    local = predicate.rsplit('/', 1)[-1]
    return marker or predicate.startswith(('^', '%')) or local.startswith(('^', '%')) or bool(REVERSE_NAME.fullmatch(local))


@contextlib.contextmanager
def open_binary(path: pathlib.Path):
    with path.open('rb') as probe:
        magic = probe.read(6)
    opener = gzip.open if magic.startswith(b'\x1f\x8b') else bz2.open if magic.startswith(b'BZh') else lzma.open if magic == b'\xfd7zXZ\x00' else open
    with opener(path, 'rb') as stream:
        yield stream


@contextlib.contextmanager
def progress(name, detail=lambda: ''):
    """Heartbeat also runs while SQLite is executing one long C operation."""
    started = time.monotonic()
    stopped = threading.Event()
    def heartbeat():
        while not stopped.wait(10):
            print(f'{name}: {time.monotonic()-started:.0f}s {detail()}', file=sys.stderr, flush=True)
    print(f'{name}...', file=sys.stderr, flush=True)
    thread = threading.Thread(target=heartbeat, daemon=True)
    thread.start()
    completed=False
    try:
        yield
        completed=True
    finally:
        stopped.set()
        thread.join()
        print(f"{name}: {'finished' if completed else 'interrupted'} after {time.monotonic()-started:.1f}s", file=sys.stderr, flush=True)


def new_stats():
    return dict(input_triples=0, source_lines=0, blank_lines=0, comment_lines=0,
                invalid_lines_skipped=0, removed_hash_predicate=0,
                removed_explicit_reverse=0, removed_non_direct_predicate=0,
                removed_non_q_endpoint=0, retained_before_dedup=0,
                vertices=0, isolated_vertices=0, unique_edges=0, self_loops=0, duplicates_removed=0,
                invalid_examples=[])


def parse_batch(task):
    """Worker processes never open SQLite or write output files."""
    source, records, end_offset, skip_invalid = task
    stats = new_stats()
    vertices, edges, labels = {}, [], set()
    for line_number, raw in records:
        line = raw.decode('utf-8-sig')
        stats['source_lines'] += 1
        if not line.strip():
            stats['blank_lines'] += 1
            continue
        if line.lstrip().startswith('#'):
            stats['comment_lines'] += 1
            continue
        try:
            subject, predicate, obj, marker = parse_triple(line)
            a, b = q_number(subject), q_number(obj)
            match = P_IRI.fullmatch(predicate)
            prop = int(match[1]) if match else None
            if prop is not None and prop > 2**63-1:
                raise ValueError('P number exceeds the supported signed 64-bit range')
        except ValueError as error:
            if not skip_invalid:
                raise ValueError(f'{source}:{line_number}: {error}') from error
            stats['invalid_lines_skipped'] += 1
            if len(stats['invalid_examples']) < 20:
                stats['invalid_examples'].append(dict(line=line_number,error=str(error)))
            continue
        stats['input_triples'] += 1
        for q in (a,b):
            if q is not None:
                vertices.setdefault(q,0)
        if '#' in predicate:
            stats['removed_hash_predicate'] += 1
        elif is_reverse(predicate,marker):
            stats['removed_explicit_reverse'] += 1
        elif prop is None:
            stats['removed_non_direct_predicate'] += 1
        else:
            labels.add(prop)
            if a is None or b is None:
                stats['removed_non_q_endpoint'] += 1
            else:
                stats['retained_before_dedup'] += 1
                edges.append((prop,a,b))
                vertices[a] = vertices[b] = 1
    return stats, sorted(vertices.items()), sorted(labels), sorted(edges), end_offset


def parsed_batches(source, offset, line_number, batch_size, workers, skip_invalid):
    with open_binary(source) as stream:
        if offset:
            # Plain files seek directly; compressed streams may need to decompress
            # their prefix again, but no previous triples are parsed or inserted.
            with progress('seeking to committed source position'):
                stream.seek(offset)
        def task():
            nonlocal line_number
            records=[]
            for _ in range(batch_size):
                line=stream.readline()
                if not line:
                    break
                line_number += 1
                records.append((line_number,line))
            return (str(source),records,stream.tell(),skip_invalid) if records else None
        if workers == 1:
            while (chunk := task()) is not None:
                yield parse_batch(chunk)
            return
        # Ordered consumption provides one resumable input prefix. Bound both
        # input payloads and completed results instead of eagerly queuing the file.
        executor=ProcessPoolExecutor(max_workers=workers,
            mp_context=multiprocessing.get_context('spawn'))
        pending=deque()
        try:
            for _ in range(2*workers):
                chunk=task()
                if chunk is None:
                    break
                pending.append(executor.submit(parse_batch,chunk))
            while pending:
                yield pending.popleft().result()
                chunk=task()
                if chunk is not None:
                    pending.append(executor.submit(parse_batch,chunk))
        finally:
            for future in pending:
                future.cancel()
            executor.shutdown(wait=True,cancel_futures=True)


def save_checkpoint(connection, state):
    connection.execute('INSERT OR REPLACE INTO checkpoint VALUES (1,?)',
                       (json.dumps(state),))


def require_free(path, needed):
    free=shutil.disk_usage(path).free
    if free < needed:
        raise OSError(f'insufficient free space at {path}: {free/2**30:.2f} GiB free, '
                      f'{needed/2**30:.2f} GiB required; committed work is retained for --resume')


def ingest(source, connection, state, work, *, batch_size, workers, skip_invalid, reserve):
    stats=state['stats']
    batches=parsed_batches(source,state['offset'],stats['source_lines'],
                           batch_size,workers,skip_invalid)
    with progress(f'reading/filtering with {workers} worker(s)',
                  lambda:f"committed {stats['input_triples']:,} triples, {stats['unique_edges']:,} unique edges"):
        try:
            for increments,vertices,labels,edges,offset in batches:
                require_free(work,reserve)
                # Data, exact counters and source position are committed together.
                # DELETE journaling permits rollback on interruption/disk errors.
                with connection:
                    for incident in (0,1):
                        before=connection.total_changes
                        connection.executemany('INSERT OR IGNORE INTO vertices VALUES (?,?)',
                            ((q,flag) for q,flag in vertices if flag==incident))
                        added=connection.total_changes-before
                        stats['vertices'] += added
                        if incident==0:
                            stats['isolated_vertices'] += added
                    before=connection.total_changes
                    connection.executemany('UPDATE vertices SET incident=1 WHERE q=? AND incident=0',
                        ((q,) for q,flag in vertices if flag))
                    stats['isolated_vertices'] -= connection.total_changes-before
                    connection.executemany('INSERT OR IGNORE INTO labels(p) VALUES (?)',((p,) for p in labels))
                    for prop,group in itertools.groupby(edges,key=lambda edge:edge[0]):
                        group=list(group)
                        added=0
                        for loops in (False,True):
                            before=connection.total_changes
                            connection.executemany('INSERT OR IGNORE INTO edges VALUES (?,?,?)',
                                (edge for edge in group if (edge[1]==edge[2])==loops))
                            unique=connection.total_changes-before
                            added += unique
                            if loops:
                                stats['self_loops'] += unique
                        stats['unique_edges'] += added
                        connection.execute('UPDATE labels SET edge_count=edge_count+? WHERE p=?',(added,prop))
                    for key,value in increments.items():
                        if key=='invalid_examples':
                            stats[key]=(stats[key]+value)[:20]
                        else:
                            stats[key] += value
                    # Worker counters for vertices/edges are zero; their exact
                    # deduplicated counts above come from actual SQLite changes.
                    stats['duplicates_removed']=stats['retained_before_dedup']-stats['unique_edges']
                    state['offset']=offset
                    save_checkpoint(connection,state)
        finally:
            batches.close()
    state['input_complete']=True
    state['phase']='ingested'
    with connection:
        save_checkpoint(connection,state)
    print(f"INPUT COMPLETE (EOF): {stats['input_triples']:,} triples; checkpoint committed",file=sys.stderr,flush=True)


def write_outputs(connection: sqlite3.Connection, stage: pathlib.Path, stats: dict):
    # Checkpointed numbering is reused when export is restarted.
    payload=connection.execute('SELECT payload FROM checkpoint WHERE id=1').fetchone()[0]
    state=json.loads(payload)
    if state['phase'] != 'numbered':
        with progress('numbering vertices'):
            connection.execute('BEGIN')
            try:
                connection.execute('DROP TABLE IF EXISTS vertex_ids')
                connection.execute('CREATE TABLE vertex_ids(q INTEGER PRIMARY KEY,id INTEGER NOT NULL UNIQUE)')
                connection.execute('INSERT INTO vertex_ids SELECT q,ROW_NUMBER() OVER (ORDER BY q)-1 FROM vertices')
                state['phase']='numbered'
                save_checkpoint(connection,state)
                connection.commit()
            except BaseException:
                connection.rollback()
                raise
    counts=dict(connection.execute('SELECT p,edge_count FROM labels ORDER BY p'))
    if not counts:
        raise ValueError('no canonical direct P labels were found; cannot produce a labelled graph')
    if stats['vertices'] == 0:
        raise ValueError('no canonical Q vertices were found')
    label_ids = {p: index for index,p in enumerate(counts, 1)}
    directory = stage
    (directory/'graph').mkdir(parents=True)
    with progress('writing vertex map'), (directory/'vertices.txt').open('w') as stream:
        for q,index in connection.execute('SELECT q,id FROM vertex_ids ORDER BY q'):
            stream.write(f'<Q{q}> {index+1}\n')
    with (directory/'edges.txt').open('w') as stream:
        for p,index in label_ids.items():
            stream.write(f'<P{p}> {index}\n')
    written=[0]
    with progress('writing graph matrices',lambda:f'{written[0]:,} edges written'), contextlib.ExitStack() as stack:
        current = None
        for p,a,b in connection.execute('SELECT e.p,s.id,t.id FROM edges e '
                'JOIN vertex_ids s ON s.q=e.source JOIN vertex_ids t ON t.q=e.target '
                'ORDER BY e.p,e.source,e.target'):
            if p != current:
                stack.close()
                filename = f'{label_ids[p]}.mtx'
                stream = stack.enter_context((directory/'graph'/filename).open('w'))
                stream.write(HEADER + f"{stats['vertices']} {stats['vertices']} {counts[p]}\n")
                current = p
            stream.write(f'{a+1} {b+1}\n')
            written[0] += 1
    # Retain the alphabet even when endpoint filtering removes every edge.
    for p,count in counts.items():
        if count == 0:
            filename = f'{label_ids[p]}.mtx'
            (directory/'graph'/filename).write_text(HEADER + f"{stats['vertices']} {stats['vertices']} 0\n")
    stats['empty_labels'] = sum(count == 0 for count in counts.values())
    stats['labels'] = len(counts)
    stats['label_edge_counts'] = {f'P{p}': count for p,count in counts.items()}
    (directory/'format.json').write_text(json.dumps(dict(
        vertex_index_base=1, vertices_file='vertices.txt', edges_file='edges.txt', graph_directory='graph',
        entity_uri_prefix=ENTITY_PREFIX, predicate_uri_prefix=DIRECT_PREFIX,
        matrix_dimensions=[stats['vertices'],stats['vertices']]),indent=2)+'\n')


def convert(source: pathlib.Path, output: pathlib.Path, *, batch_size=50000,
            cache_mb=256, temp_dir=None, skip_invalid=False, workers=1,
            work_dir=None, resume=False, keep_work=False, min_free_gb=2):
    source,output=pathlib.Path(source).resolve(),pathlib.Path(output).resolve()
    if output.exists():
        raise ValueError(f'output already exists: {output}')
    if min(batch_size,cache_mb,workers)<1 or not math.isfinite(min_free_gb) or min_free_gb<0:
        raise ValueError('batch_size, cache_mb and workers must be positive; min_free_gb must be nonnegative')
    if work_dir is not None and temp_dir is not None:
        raise ValueError('use either --work-dir or --temp-dir, not both')
    if sqlite3.sqlite_version_info < (3,25,0):
        raise ValueError('SQLite >= 3.25 is required')
    output.parent.mkdir(parents=True,exist_ok=True)
    work=pathlib.Path(work_dir).resolve() if work_dir is not None else (
        pathlib.Path(temp_dir).resolve() if temp_dir is not None else output.parent)/(output.name+'.work')
    database=work/'graph.sqlite'
    reserve=int(min_free_gb*2**30)
    if resume:
        if not database.is_file():
            raise ValueError(f'no checkpoint database at {database}')
    elif work.exists():
        raise ValueError(f'work directory already exists: {work}; use --resume or choose a new path')
    else:
        work.mkdir(parents=True)
    print(f'work database: {database}',file=sys.stderr,flush=True)
    print(f'free: work={shutil.disk_usage(work).free/2**30:.1f} GiB, output={shutil.disk_usage(output.parent).free/2**30:.1f} GiB',file=sys.stderr,flush=True)
    try:
        with contextlib.closing(sqlite3.connect(database)) as connection:
            # Working data is recoverable now, not disposable journal-free scratch.
            connection.execute('PRAGMA journal_mode=DELETE')
            connection.execute('PRAGMA synchronous=NORMAL')
            connection.execute('PRAGMA temp_store=FILE')
            connection.execute(f'PRAGMA cache_size=-{cache_mb*1024}')
            connection.execute('PRAGMA mmap_size=0')
            connection.set_progress_handler(lambda:0,100000)
            if resume:
                try:
                    state=json.loads(connection.execute('SELECT payload FROM checkpoint WHERE id=1').fetchone()[0])
                except (sqlite3.Error,TypeError) as error:
                    raise ValueError('database has no resumable checkpoint (legacy databases are not supported here)') from error
                if state.get('version')!=3 or state.get('layout')!='lagraph' or state['source']!=str(source) or state['output']!=str(output) or state['skip_invalid']!=skip_invalid:
                    raise ValueError('checkpoint source/output/filter settings do not match this run')
                if not state['input_complete']:
                    info=source.stat()
                    if (info.st_size,info.st_mtime_ns)!=(state['source_size'],state['source_mtime_ns']):
                        raise ValueError('source file changed since checkpoint')
                print(f"resuming: {state['phase']}, {state['stats']['input_triples']:,} committed triples, input_complete={state['input_complete']}",file=sys.stderr,flush=True)
            else:
                info=source.stat()
                state=dict(version=3,layout='lagraph',source=str(source),source_size=info.st_size,
                    source_mtime_ns=info.st_mtime_ns,output=str(output),skip_invalid=skip_invalid,
                    phase='reading',input_complete=False,offset=0,stats=new_stats())
                connection.executescript('BEGIN; CREATE TABLE checkpoint(id INTEGER PRIMARY KEY,payload TEXT NOT NULL); '
                    'CREATE TABLE labels(p INTEGER PRIMARY KEY,edge_count INTEGER NOT NULL DEFAULT 0); '
                    'CREATE TABLE vertices(q INTEGER PRIMARY KEY,incident INTEGER NOT NULL); '
                    'CREATE TABLE edges(p INTEGER,source INTEGER,target INTEGER,PRIMARY KEY(p,source,target)) WITHOUT ROWID;')
                save_checkpoint(connection,state)
                connection.commit()
            if not state['input_complete']:
                require_free(work,reserve)
                ingest(source,connection,state,work,batch_size=batch_size,workers=workers,
                       skip_invalid=skip_invalid,reserve=reserve)
            stats=state['stats']
            removed=sum(stats[key] for key in ('removed_hash_predicate','removed_explicit_reverse',
                'removed_non_direct_predicate','removed_non_q_endpoint'))
            assert stats['input_triples']==removed+stats['duplicates_removed']+stats['unique_edges']
            require_free(work,reserve)
            # Conservative text-size bound: one matrix body and one vertex map.
            # The numbering table/index budget is an estimate, not a hard bound.
            max_q=connection.execute('SELECT q FROM vertices ORDER BY q DESC LIMIT 1').fetchone()
            digits=len(str(max(stats['vertices'],1)))
            maps=stats['vertices']*(len(str(max_q[0] if max_q else 0))+digits+5)
            labels=connection.execute('SELECT COUNT(*) FROM labels').fetchone()[0]
            export_bytes=stats['unique_edges']*(2*digits+2)+maps+labels*512+10*1024**2
            mapping_bytes=80*stats['vertices'] if state['phase']!='numbered' else 0
            print(f"planned remaining disk: text outputs <= {export_bytes/2**30:.1f} GiB, numbering estimate {mapping_bytes/2**30:.1f} GiB, reserve {min_free_gb:g} GiB",file=sys.stderr,flush=True)
            same_device=work.stat().st_dev==output.parent.stat().st_dev
            require_free(output.parent,export_bytes+(mapping_bytes if same_device else 0)+reserve)
            if not same_device:
                require_free(work,mapping_bytes+reserve)
            stage=pathlib.Path(tempfile.mkdtemp(prefix=f'.{output.name}-',dir=output.parent))
            try:
                write_outputs(connection,stage,stats)
                report=dict(source=str(source),format='N-Triples',input_complete=True,
                    parser_workers=workers,vertex_order='numeric Q order',label_order='numeric P order',
                    filters=dict(vertices='canonical Q subjects/objects of every parsed input triple',
                        edges='canonical Q--http://www.wikidata.org/prop/direct/P-->Q',
                        precedence=['hash predicate','explicit reverse','non-direct predicate','non-Q endpoint'],
                        duplicate_key=['subject Q','predicate P','object Q'],
                        self_loops='retained',reciprocal_edges='retained',redirects='not merged'),**stats)
                (stage/'report.json').write_text(json.dumps(report,indent=2)+'\n')
                (stage/'report.txt').write_text('\n'.join(f'{key}: {value}' for key,value in stats.items()
                    if not isinstance(value,(dict,list)))+'\n')
                stage.rename(output)
            finally:
                if stage.exists():
                    shutil.rmtree(stage)
    except BaseException:
        print(f'committed work retained at {database}; rerun with --resume and the same source/output/work path',file=sys.stderr,flush=True)
        raise
    if not keep_work:
        # Delete only files belonging to this converter, never a whole user tree.
        for name in ('graph.sqlite','graph.sqlite-journal'):
            (work/name).unlink(missing_ok=True)
        if not any(work.iterdir()):
            work.rmdir()
    return report


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source',type=pathlib.Path,help='N-Triples dump, optionally gzip/bzip2/xz compressed')
    parser.add_argument('-o','--output',type=pathlib.Path,default=pathlib.Path('build/wikidata'))
    parser.add_argument('--work-dir',type=pathlib.Path,help='persistent working directory; default: <output>.work on disk')
    parser.add_argument('--temp-dir',type=pathlib.Path,help='legacy alternative: create <output-name>.work inside this existing directory')
    parser.add_argument('--workers',type=int,default=1,help='parallel parser processes (default: 1); decompression and SQLite writes stay sequential')
    parser.add_argument('--resume',action='store_true',help='resume the last committed checkpoint')
    parser.add_argument('--keep-work',action='store_true',help='keep the database after successful export')
    parser.add_argument('--min-free-gb',type=float,default=2,help='free-space reserve in GiB (default: 2)')
    parser.add_argument('--batch-size',type=int,default=50000,help='physical input lines per parser batch')
    parser.add_argument('--cache-mb',type=int,default=256,help='SQLite page cache budget in MiB')
    parser.add_argument('--skip-invalid',action='store_true',help='explicitly skip malformed lines and report them')
    args=parser.parse_args(argv)
    try:
        report=convert(args.source,args.output,batch_size=args.batch_size,cache_mb=args.cache_mb,
            temp_dir=args.temp_dir,skip_invalid=args.skip_invalid,workers=args.workers,
            work_dir=args.work_dir,resume=args.resume,keep_work=args.keep_work,min_free_gb=args.min_free_gb)
    except KeyboardInterrupt:
        parser.exit(130,'interrupted; committed work is available for --resume\n')
    except (OSError,ValueError,sqlite3.Error) as error:
        parser.exit(1,f'conversion: {error}\n')
    print(f"Unique vertices: {report['vertices']} (isolated: {report['isolated_vertices']})")
    print(f"Unique edges: {report['unique_edges']}; duplicates removed: {report['duplicates_removed']}")
    print(f"Labels: {report['labels']}; output: {args.output}")
    print(f"Full report: {args.output/'report.json'}")
    return 0


if __name__=='__main__':
    sys.exit(main())
