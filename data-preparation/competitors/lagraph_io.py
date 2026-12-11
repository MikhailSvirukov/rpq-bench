"""Streaming exports from LAGraph matrices; no database connection is made."""
from __future__ import annotations
import argparse
from collections import Counter
from contextlib import ExitStack
import csv
import json
import mmap
from pathlib import Path
import re
import shlex
import struct
import tempfile


def short_name(term, prefix=''):
    """Use the same namespace-free value in graph properties and queries.

    format.json describes the input namespace; it never asks us to prepend it.
    Unknown full IRIs are rejected instead of silently creating unmatchable data.
    """
    if term.startswith('<') and term.endswith('>'):
        term = term[1:-1]
    prefixes = ([prefix] if prefix else []) + [
        scheme + namespace
        for scheme in ('http://', 'https://')
        for namespace in ('www.wikidata.org/entity/',
                          'www.wikidata.org/prop/direct/',
                          'yago-knowledge.org/resource/')]
    for namespace in prefixes:
        if term.startswith(namespace):
            term = term[len(namespace):]
            break
    if not term or re.match(r'^[A-Za-z][A-Za-z0-9+.-]*:', term):
        raise ValueError(f'unsupported or empty local name: {term!r}; '
                         'supply the input namespace with --vertex-prefix or --label-prefix')
    return term


def relation_type(value):
    # Encode bytes only when the local name is not a legal relationship type.
    return 'R' + value.encode('utf-8').hex()


def readable_relation_type(value):
    """A shared namespace-free relationship name; export rejects collisions."""
    value = short_name(value)
    return value if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', value) else relation_type(value)


def quad_name(value):
    """Keep local names readable and make other names legal, without collisions.

    N_ is reserved for escaped names. Escaping underscores inside that namespace
    keeps e.g. 'a-b', 'a_2Db' and 'N_a_2Db' distinct. true/false must not become
    Boolean literals when used as fixed endpoints in MQL.
    """
    if (re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*', value)
            and value not in ('true', 'false') and not value.startswith('N_')):
        return value
    return 'N_' + ''.join(chr(b) if 65 <= b <= 90 or 97 <= b <= 122 or 48 <= b <= 57
                          else f'_{b:02X}' for b in value.encode('utf-8'))


class QuadVertexNames:
    """Disk-backed dense ID -> name lookup, rather than a graph-sized Python dict.

    The offset file takes eight bytes per vertex. Both files are temporary;
    mmap lets the OS page them without loading every name into Python's heap.
    """
    def __init__(self, folder, n):
        self.n = n
        self.offset_file = tempfile.TemporaryFile(dir=folder)
        self.name_file = tempfile.TemporaryFile(dir=folder)
        self.offset_file.truncate(8 * n)
        self.offsets = mmap.mmap(self.offset_file.fileno(), 0) if n else None
        self.names = None

    def add(self, ident, name):
        struct.pack_into('<Q', self.offsets, 8 * (ident - 1), self.name_file.tell())
        self.name_file.write(name.encode('ascii') + b'\n')

    def seal(self):
        self.name_file.flush()
        if self.name_file.tell():
            self.names = mmap.mmap(self.name_file.fileno(), 0, access=mmap.ACCESS_READ)

    def __getitem__(self, ident):
        if not 1 <= ident <= self.n:
            raise ValueError(f'vertex ID {ident} outside 1..{self.n}')
        start, = struct.unpack_from('<Q', self.offsets, 8 * (ident - 1))
        end = self.names.find(b'\n', start)
        return self.names[start:end].decode('ascii')

    def close(self):
        for resource in (self.names, self.offsets, self.name_file, self.offset_file):
            if resource is not None:
                resource.close()


def mapping(path):
    with path.open(encoding='utf-8-sig') as f:
        for number, raw in enumerate(f, 1):
            if not raw.strip() or raw.lstrip().startswith('#'):
                continue
            fields = raw.rstrip().rsplit(maxsplit=1)
            if len(fields) == 2 and fields[1].isascii() and fields[1].isdecimal():
                term, ident = fields[0], int(fields[1])
            else:
                fields = raw.strip().split(maxsplit=1)
                if len(fields) != 2 or not fields[0].isascii() or not fields[0].isdecimal():
                    raise ValueError(f'{path}:{number}: expected RDF-term ID or ID RDF-term')
                ident, term = int(fields[0]), fields[1]
            if ident < 1:
                raise ValueError(f'{path}:{number}: IDs must be positive and one-based')
            yield ident, term


def header(path):
    with path.open() as f:
        if f.readline().lower().split() != ['%%matrixmarket', 'matrix', 'coordinate', 'pattern', 'general']:
            raise ValueError(f'{path}: expected a general Boolean pattern MatrixMarket matrix')
        for line in f:
            if line.strip() and not line.lstrip().startswith('%'):
                fields = list(map(int, line.split()))
                if len(fields) != 3 or fields[0] != fields[1] or min(fields) < 0:
                    raise ValueError(f'{path}: invalid dimensions')
                return fields[0], fields[2]
    raise ValueError(f'{path}: missing dimensions')


def entries(path, n, expected):
    count = 0
    with path.open() as f:
        f.readline()
        for line in f:
            if line.strip() and not line.lstrip().startswith('%'):
                break  # dimension/count line
        for number, line in enumerate(f):
            if not line.strip() or line.lstrip().startswith('%'):
                continue
            fields = line.split()
            if len(fields) != 2:
                raise ValueError(f'{path}: malformed coordinate')
            a, b = map(int, fields)
            if not (1 <= a <= n and 1 <= b <= n):
                raise ValueError(f'{path}: coordinate outside 1..{n}: {a}, {b}')
            count += 1
            yield a, b
    if count != expected:
        raise ValueError(f'{path}: declared {expected} edges, read {count}')


class UniqueIDs:
    """An exact N-bit bitmap, about 12 MB for the current Wikidata graph."""
    def __init__(self, n):
        self.n, self.count = n, 0
        self.bits = bytearray((n + 7) // 8)

    def add(self, value):
        if not 1 <= value <= self.n:
            raise ValueError(f'vertex ID {value} outside 1..{self.n}')
        byte, bit = divmod(value - 1, 8)
        if self.bits[byte] & (1 << bit):
            raise ValueError(f'duplicate vertex ID: {value}')
        self.bits[byte] |= 1 << bit
        self.count += 1

    def finish(self):
        if self.count != self.n:
            raise ValueError(f'expected {self.n} vertex IDs, got {self.count}')


def validate_output(folder, engine, n, label_info, files=None, names=None):
    """Re-read converted files, counting vertices and edges for every label."""
    vertices = UniqueIDs(n)
    counts = Counter()
    if engine == 'falkordb':
        with (folder / 'Vertex.csv').open(newline='') as f:
            reader = csv.reader(f)
            if next(reader) != ['id:ID', 'iri:STRING']:
                raise ValueError('unexpected node CSV schema')
            for row in reader:
                if len(row) != 2:
                    raise ValueError('malformed node CSV row')
                vertices.add(int(row[0]))
        for ident in label_info:
            with (folder / f'E{ident}.csv').open(newline='') as f:
                reader = csv.reader(f)
                if next(reader) != [':START_ID', ':END_ID']:
                    raise ValueError('unexpected relationship CSV schema')
                for row in reader:
                    if len(row) != 2 or not all(1 <= int(x) <= n for x in row):
                        raise ValueError('malformed relationship CSV row')
                    counts[ident] += 1
    else:
        node = re.compile(r'([A-Za-z][A-Za-z0-9_]*) :Vertex id:([1-9][0-9]*) iri:(".*")\Z')
        with (folder / 'graph.qm').open() as f:
            for _ in range(n):
                match = node.fullmatch(f.readline().rstrip('\n'))
                if not match:
                    raise ValueError('malformed Quad Model vertex record')
                ident, value = int(match[2]), json.loads(match[3])
                vertices.add(ident)
                if not isinstance(value, str) or match[1] != quad_name(value) or match[1] != names[ident]:
                    raise ValueError('vertex name does not match the source vertex map')
            for ident, item in sorted(label_info.items()):
                for a, b in entries(files[ident], n, item['edges']):
                    expected = f'{names[a]}->{names[b]} :{item["type"]}\n'
                    if f.readline() != expected:
                        raise ValueError(f'label {ident}: exported edge differs from the source matrix')
                    counts[ident] += 1
            if f.read(1):
                raise ValueError('unexpected records after the last Quad Model edge')
    vertices.finish()
    for ident, item in label_info.items():
        if counts[ident] != item['edges']:
            raise ValueError(f'label {ident}: expected {item["edges"]}, wrote {counts[ident]}')
    return dict(vertices=vertices.count, edges=sum(counts.values()),
                label_counts={str(k): counts[k] for k in label_info})


def run(engine):
    ap = argparse.ArgumentParser(description=f'Export a prepared LAGraph dataset for {engine}; never import into a database.')
    ap.add_argument('input', type=Path, help='dataset directory; map paths are read from format.json when supplied')
    ap.add_argument('output', type=Path, help='new directory, never overwritten')
    ap.add_argument('--validate', action='store_true', help='re-read output and compare all vertex/edge counts with input, per label')
    ap.add_argument('--vertex-prefix', help='input vertex namespace to remove; otherwise read format.json (never prepend)')
    ap.add_argument('--label-prefix', help='input edge namespace to remove; otherwise read format.json (never prepend)')
    args = ap.parse_args()
    source, output = args.input.resolve(), args.output.resolve()
    if output.exists() or source == output or source in output.parents:
        ap.error('output must be new and outside the input dataset')
    metadata = json.loads((source / 'format.json').read_text()) if (source / 'format.json').exists() else {}
    vertices_path = source / metadata.get('vertices_file', 'vertices.txt')
    edges_path = source / metadata.get('edges_file', 'edges.txt')
    graph_path = source / metadata.get('graph_directory', 'graph')
    vp = args.vertex_prefix if args.vertex_prefix is not None else metadata.get('entity_uri_prefix', '')
    ep = args.label_prefix if args.label_prefix is not None else metadata.get('predicate_uri_prefix', '')
    label_info, types = {}, set()
    for ident, term in mapping(edges_path):
        expanded = short_name(term, ep)
        typename = readable_relation_type(expanded) if engine == 'falkordb' else quad_name(expanded)
        if ident in label_info or typename in types:
            raise ValueError('edge map IDs and exported relationship types must be unique')
        types.add(typename)
        label_info[ident] = dict(iri=expanded, type=typename)
    if not label_info:
        raise ValueError('empty edge map')
    files = {}
    for path in graph_path.iterdir():
        if path.suffix in ('.txt', '.mtx') and path.stem.isascii() and path.stem.isdecimal():
            ident = int(path.stem)
            if ident in files:
                raise ValueError(f'ambiguous matrix files for label {ident}')
            files[ident] = path
    omitted = set(metadata.get('omitted_empty_label_ids', []))
    if not omitted <= label_info.keys() or files.keys() != label_info.keys() - omitted:
        raise ValueError('graph filenames must match edges.txt except explicitly omitted empty labels')
    for ident in omitted:
        del label_info[ident]
    sizes = set()
    for ident, path in files.items():
        n, count = header(path)
        sizes.add(n)
        label_info[ident]['edges'] = count
    if len(sizes) != 1:
        raise ValueError('all matrices must have identical dimensions')
    n = sizes.pop()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f'.{output.name}-', dir=output.parent) as temporary, ExitStack() as cleanup:
        folder = Path(temporary)
        bitmap = UniqueIDs(n)
        names = None
        if engine == 'falkordb':
            with (folder / 'Vertex.csv').open('w', newline='') as f:
                writer = csv.writer(f, lineterminator='\n')
                writer.writerow(['id:ID', 'iri:STRING'])
                for ident, term in mapping(vertices_path):
                    bitmap.add(ident)
                    writer.writerow([ident, short_name(term, vp)])
        else:
            names = QuadVertexNames(folder, n)
            cleanup.callback(names.close)
            with (folder / 'graph.qm').open('w') as f:
                for ident, term in mapping(vertices_path):
                    bitmap.add(ident)
                    value = short_name(term, vp)
                    name = quad_name(value)
                    names.add(ident, name)
                    f.write(f'{name} :Vertex id:{ident} iri:{json.dumps(value, ensure_ascii=False)}\n')
            names.seal()
        bitmap.finish()
        del bitmap
        for ident, path in sorted(files.items()):
            item = label_info[ident]
            if engine == 'falkordb':
                with (folder / f'E{ident}.csv').open('w', newline='') as f:
                    writer = csv.writer(f, lineterminator='\n')
                    writer.writerow([':START_ID', ':END_ID'])
                    writer.writerows(entries(path, n, item['edges']))
            else:
                with (folder / 'graph.qm').open('a') as f:
                    for a, b in entries(path, n, item['edges']):
                        f.write(f'{names[a]}->{names[b]} :{item["type"]}\n')
            print(f'label {ident}: {item["edges"]:,} edges', flush=True)
        report = dict(engine=engine, input=str(source), vertices=n,
                      edges=sum(item['edges'] for item in label_info.values()),
                      vertex_prefix='', label_prefix='',
                      naming='local-name-v1' if engine == 'falkordb' else 'quad-local-names-v2',
                      labels=label_info)
        if args.validate:
            report['validation'] = validate_output(folder, engine, n, label_info, files, names)
        if engine == 'falkordb':
            command = ['falkordb-bulk-insert', 'GRAPH_NAME', '--enforce-schema', '--id-type', 'INTEGER',
                       '--nodes', 'Vertex.csv', '--index', 'Vertex:id', '--index', 'Vertex:iri']
            for ident, item in sorted(label_info.items()):
                if item['edges']:
                    command += ['--relations-with-type', item['type'], f'E{ident}.csv']
            recipe = 'Run from this directory with the official bulk loader:\n' + shlex.join(command) + '\n'
        elif engine == 'millenniumdb':
            recipe = 'MillenniumDB v1.0.0:\nmdb import graph.qm /path/to/NEW_DATABASE\n'
        else:
            recipe = 'PathFinder BFFV/PathFinder main:\npf-import graph.qm /path/to/NEW_DATABASE -m quad\n'
        (folder / 'IMPORT.txt').write_text(recipe)
        (folder / 'conversion.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
        folder.rename(output)
    print(f'Exported {n:,} vertices and {report["edges"]:,} edges to {output}')
    if args.validate:
        print('Validation passed: vertices and stored edges match the source for every label.')
