"""Exact, disk-backed graph assembly for the YAGO and Pokec converters."""
from collections import Counter
import argparse
import bz2
import contextlib
import gzip
import json
import lzma
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import time

HEADER = '%%MatrixMarket matrix coordinate pattern general\n%%GraphBLAS type bool\n'


@contextlib.contextmanager
def open_text(path):
    path = Path(path)
    with path.open('rb') as stream:
        magic = stream.read(6)
    if magic.startswith(b'7z\xbc\xaf\x27\x1c'):
        raise ValueError('extract the .7z archive before conversion')
    opener = (gzip.open if magic.startswith(b'\x1f\x8b') else
              bz2.open if magic.startswith(b'BZh') else
              lzma.open if magic == b'\xfd7zXZ\x00' else open)
    with opener(path, 'rt', encoding='utf-8-sig') as stream:
        yield stream


class GraphStore:
    """Batch local string dictionaries; global identity is checked by SQLite.

    Internal row IDs are never exposed. Final dense IDs are assigned in sorted
    term order, so input order and batch size cannot change the exported maps.
    """
    def __init__(self, output, work_dir=None, batch_size=50000, cache_mb=256):
        self.output = Path(output).resolve()
        self.work = Path(work_dir).resolve() if work_dir else self.output.with_name(self.output.name+'.work')
        if self.output.exists() or self.work.exists():
            raise ValueError('output and work directories must not already exist')
        if self.output == self.work or self.output in self.work.parents or self.work in self.output.parents:
            raise ValueError('output and work directories must be separate')
        if batch_size < 1 or cache_mb < 1:
            raise ValueError('batch size and cache budget must be positive')
        self.output.parent.mkdir(parents=True, exist_ok=True)
        self.work.mkdir(parents=True)
        self.db = sqlite3.connect(self.work/'graph.sqlite')
        self.db.execute('PRAGMA journal_mode=DELETE')
        self.db.execute('PRAGMA synchronous=NORMAL')
        self.db.execute('PRAGMA temp_store=FILE')
        self.db.execute(f'PRAGMA cache_size=-{cache_mb*1024}')
        self.db.executescript('''
            CREATE TABLE vertices(id INTEGER PRIMARY KEY,term TEXT NOT NULL UNIQUE,incident INTEGER NOT NULL);
            CREATE TABLE labels(id INTEGER PRIMARY KEY,term TEXT NOT NULL UNIQUE);
            CREATE TABLE edges(label INTEGER,source INTEGER,target INTEGER,
                PRIMARY KEY(label,source,target)) WITHOUT ROWID;
            CREATE TEMP TABLE batch_edges(label TEXT,source TEXT,target TEXT);
        ''')
        self.vertices, self.labels, self.edges = {}, set(), []
        self.batch_size, self.pending = batch_size, 0
        self.stats = Counter(input_triples=0, retained_before_dedup=0)
        self.started = self.last_report = time.monotonic()

    def vertex(self, term, incident=0):
        if term is not None:
            self.vertices[term] = max(self.vertices.get(term, 0), incident)

    def label(self, term):
        self.labels.add(term)

    def edge(self, label, source, target):
        self.vertex(source, 1)
        self.vertex(target, 1)
        self.label(label)
        self.edges.append((label, source, target))
        self.stats['retained_before_dedup'] += 1

    def tick(self):
        self.pending += 1
        if self.pending >= self.batch_size:
            self.flush()
        now = time.monotonic()
        if now-self.last_report >= 10:
            print(f"read: {self.stats['input_triples']:,} records; {now-self.started:.0f}s", file=sys.stderr, flush=True)
            self.last_report = now

    def flush(self):
        with self.db:
            self.db.executemany('INSERT INTO vertices(term,incident) VALUES (?,?) '
                'ON CONFLICT(term) DO UPDATE SET incident=MAX(incident,excluded.incident)', self.vertices.items())
            self.db.executemany('INSERT OR IGNORE INTO labels(term) VALUES (?)', ((s,) for s in self.labels))
            self.db.executemany('INSERT INTO batch_edges VALUES (?,?,?)', self.edges)
            self.db.execute('INSERT OR IGNORE INTO edges SELECT l.id,s.id,t.id FROM batch_edges b '
                'JOIN labels l ON l.term=b.label JOIN vertices s ON s.term=b.source JOIN vertices t ON t.term=b.target')
            self.db.execute('DELETE FROM batch_edges')
        self.vertices.clear()
        self.labels.clear()
        self.edges.clear()
        self.pending = 0

    def finish(self, *, entity_prefix='', predicate_prefix='', numeric_vertices=False, metadata=None):
        self.flush()
        print('INPUT COMPLETE (EOF); numbering vertices and counting exact edges...', file=sys.stderr, flush=True)
        n = self.db.execute('SELECT COUNT(*) FROM vertices').fetchone()[0]
        if not n:
            raise ValueError('no accepted vertices found')
        order = 'CAST(term AS INTEGER)' if numeric_vertices else 'term COLLATE BINARY'
        with self.db:
            self.db.execute('CREATE TABLE vertex_ids(original INTEGER PRIMARY KEY,id INTEGER NOT NULL UNIQUE)')
            self.db.execute('INSERT INTO vertex_ids SELECT id,ROW_NUMBER() OVER (ORDER BY '+order+') FROM vertices')
            self.db.execute('CREATE TABLE label_ids(original INTEGER PRIMARY KEY,id INTEGER NOT NULL UNIQUE)')
            self.db.execute('INSERT INTO label_ids SELECT id,ROW_NUMBER() OVER (ORDER BY term COLLATE BINARY) FROM labels')
        counts = list(self.db.execute('SELECT l.id,m.id,l.term,COUNT(e.label) FROM labels l '
            'JOIN label_ids m ON m.original=l.id LEFT JOIN edges e ON e.label=l.id GROUP BY l.id ORDER BY m.id'))
        if not counts:
            raise ValueError('no forward labels found')
        self.stats.update(vertices=n, labels=len(counts), unique_edges=sum(c[3] for c in counts),
            isolated_vertices=self.db.execute('SELECT COUNT(*) FROM vertices WHERE incident=0').fetchone()[0],
            self_loops=self.db.execute('SELECT COUNT(*) FROM edges WHERE source=target').fetchone()[0],
            empty_labels=sum(c[3] == 0 for c in counts))
        self.stats['duplicates_removed'] = self.stats['retained_before_dedup']-self.stats['unique_edges']
        stage = Path(tempfile.mkdtemp(prefix='.'+self.output.name+'-', dir=self.output.parent))
        try:
            (stage/'graph').mkdir()
            with (stage/'vertices.txt').open('w', encoding='utf-8') as stream:
                for term, ident in self.db.execute('SELECT v.term,m.id FROM vertices v JOIN vertex_ids m ON m.original=v.id ORDER BY m.id'):
                    stream.write(f'<{term}> {ident}\n')
            with (stage/'edges.txt').open('w', encoding='utf-8') as stream:
                for _, ident, term, _ in counts:
                    stream.write(f'<{term}> {ident}\n')
            for original, ident, term, count in counts:
                print(f'writing graph/{ident}.mtx: {term}, {count:,} edges', file=sys.stderr, flush=True)
                with (stage/'graph'/f'{ident}.mtx').open('w') as stream:
                    stream.write(HEADER+f'{n} {n} {count}\n')
                    for a, b in self.db.execute('SELECT s.id,t.id FROM edges e '
                            'JOIN vertex_ids s ON s.original=e.source JOIN vertex_ids t ON t.original=e.target '
                            'WHERE e.label=? ORDER BY e.source,e.target', (original,)):
                        stream.write(f'{a} {b}\n')
            info = dict(vertex_index_base=1, vertices_file='vertices.txt', edges_file='edges.txt',
                graph_directory='graph', entity_uri_prefix=entity_prefix, predicate_uri_prefix=predicate_prefix,
                matrix_dimensions=[n,n])
            (stage/'format.json').write_text(json.dumps(info, indent=2)+'\n')
            report = dict(self.stats, input_complete=True, label_edge_counts={c[2]:c[3] for c in counts},
                **(metadata or {}))
            (stage/'report.json').write_text(json.dumps(report, indent=2)+'\n')
            (stage/'report.txt').write_text('\n'.join(f'{k}: {v}' for k,v in self.stats.items())+'\n')
            stage.rename(self.output)
        finally:
            if stage.exists():
                shutil.rmtree(stage)
        self.db.close()
        (self.work/'graph.sqlite').unlink()
        self.work.rmdir()
        return report

    def close(self):
        self.db.close()


def options(description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument('source', type=Path)
    parser.add_argument('-o', '--output', type=Path, required=True)
    parser.add_argument('--work-dir', type=Path)
    parser.add_argument('--batch-size', type=int, default=50000)
    parser.add_argument('--cache-mb', type=int, default=256)
    return parser


def cli(parser, run):
    args = parser.parse_args()
    try:
        report = run(args)
    except KeyboardInterrupt:
        parser.exit(130, 'interrupted; no final output published\n')
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(1, f'conversion: {error}\n')
    print(f"Vertices: {report['vertices']}; isolated: {report['isolated_vertices']}")
    print(f"Unique edges: {report['unique_edges']}; duplicates removed: {report['duplicates_removed']}")
