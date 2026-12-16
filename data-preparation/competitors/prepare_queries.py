#!/usr/bin/env python3
"""Prepare shared MillenniumDB/PathFinder MQL and PathFinder launcher triples.

Inputs are numbered source/path/destination rows for Wikidata and YAGO.
Outputs use the same namespace-free identifiers as the graph exporter.
No database is contacted and no graph matrices are read or generated.
"""
import argparse
import csv
import importlib.util
from pathlib import Path
import re

from lagraph_io import quad_name, short_name

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location('rpq_query_compiler', REPO / 'lagraph/prepare_queries.py')
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)


def invert(tree):
    if tree[0] == 'label':
        return ('label', (tree[1][0], not tree[1][1]))
    if tree[0] == '/':
        return ('/', invert(tree[2]), invert(tree[1]))
    return (tree[0], *(invert(c) for c in tree[1:]))


class Parser(base.PathParser):
    def __init__(self, text):
        self.tokens, position = [], 0
        for match in re.finditer(r'<[^<>]+>|[/|*+?()^]|\s+', text):
            if match.start() != position:
                raise ValueError(f'unsupported syntax: {text[position:]}')
            if not match.group().isspace():
                self.tokens.append(match.group())
            position = match.end()
        if position != len(text):
            raise ValueError(f'unsupported syntax: {text[position:]}')
        self.position = 0

    def repeat(self):
        flip = False
        while self.take('^'):
            flip = not flip
        result = super().repeat()
        return invert(result) if flip else result


def normalize_labels(tree):
    if tree[0] == 'label':
        name, inverse = tree[1]
        return ('label', (short_name(name), inverse))
    return (tree[0], *(normalize_labels(child) for child in tree[1:]))


def endpoint(term):
    if term.startswith('?'):
        return None
    if not (term.startswith('<') and term.endswith('>')):
        raise ValueError('only IRI endpoints are supported in these workloads')
    return short_name(term)


def parse_query(ident, raw):
    term = r'(?:\?[^\s]+|<[^<>]+>)'
    match = re.fullmatch(f'({term})\\s+(.+?)\\s+({term})', raw)
    if not match:
        raise ValueError(f'{ident}: expected source path destination')
    s, expression, t = match.groups()
    tree = normalize_labels(Parser(expression).parse())
    return dict(id=str(ident), source=endpoint(s), target=endpoint(t), tree=tree, raw=raw)


def path_expression(tree, atom):
    op = tree[0]
    if op == 'label':
        name, inverse = tree[1]
        return ('^' if inverse else '') + atom(quad_name(name))
    if op in ('/', '|'):
        return '(' + path_expression(tree[1], atom) + op + path_expression(tree[2], atom) + ')'
    return '(' + path_expression(tree[1], atom) + ')' + op


def mql_expression(tree):
    return path_expression(tree, lambda name: ':' + name)


def mql(query, semantic):
    mode = dict(simple='ALL ACYCLIC', trails='ALL TRAILS', shortest='ALL SHORTEST WALKS')[semantic]
    def node(name, value):
        return '(' + (quad_name(value) if value is not None else '?' + name) + ')'
    return (f'MATCH {node("source", query["source"])}=[{mode} ?path '
            f'{mql_expression(query["tree"])}]=>{node("target", query["target"])} RETURN ?path')


def pathfinder_triple(query):
    """No MATCH, semantic or LIMIT: the batch launcher supplies those parts."""
    def node(name, value):
        return '<' + quad_name(value) + '>' if value is not None else '?' + name
    expression = path_expression(query['tree'], lambda name: '<' + name + '>')
    return f'{node("source", query["source"])} {expression} {node("target", query["target"])}'


def read_workload(path):
    result = []
    for line in path.read_text().splitlines():
        if line.strip():
            ident, raw = line.split(',', 1)
            if not ident.isascii() or not ident.isdecimal() or int(ident) < 1:
                raise ValueError(f'{path}: expected a positive query ID')
            result.append(parse_query(ident, raw))
    if len({int(query['id']) for query in result}) != len(result):
        raise ValueError(f'{path}: duplicate query IDs')
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--wiki', type=Path, default=Path(__file__).parent/'sources/wiki.tsv', help='number,source path destination rows')
    ap.add_argument('--yago', type=Path, default=Path(__file__).parent/'sources/yago.tsv', help='number,source path destination rows')
    ap.add_argument('--output', type=Path, required=True, help='new directory, never overwritten')
    ap.add_argument('--limit', '--limits', dest='limits', nargs='+', type=int,
                    default=[100000, 1000000], help='global result limits (default: 100000 1000000)')
    args = ap.parse_args()
    if any(limit < 1 for limit in args.limits) or len(set(args.limits)) != len(args.limits):
        ap.error('limits must be positive and distinct')
    if args.output.exists():
        ap.error('output already exists')
    workloads = [('wiki', read_workload(args.wiki)), ('yago', read_workload(args.yago))]
    args.output.mkdir(parents=True)
    triples = args.output/'pathfinder-triples'
    triples.mkdir()
    manifest = []
    for dataset, workload in workloads:
        path = triples/f'{dataset}.txt'
        with path.open('w') as stream:
            for query in workload:
                stream.write(f'{query["id"]},{pathfinder_triple(query)}\n')
                manifest.append(dict(dataset=dataset, query_id=query['id'], format='triple',
                                     semantic='', limit='', file=f'pathfinder-triples/{path.name}'))
    for limit in args.limits:
        folder = args.output/f'mql-limit-{limit}'
        folder.mkdir()
        for dataset, workload in workloads:
            for semantic, suffix in [('simple', 'acyclic'), ('trails', 'trails'), ('shortest', 'shortest')]:
                path = folder/f'{dataset}-all-{suffix}.mql'
                with path.open('w') as stream:
                    for query in workload:
                        statement = mql(query, semantic) + f' LIMIT {limit}'
                        stream.write(f'{query["id"]},{statement}\n')
                        manifest.append(dict(dataset=dataset, query_id=query['id'], format='mql',
                                             semantic=semantic, limit=limit, file=f'{folder.name}/{path.name}'))
                print(f'{dataset}: {len(workload)} {semantic} queries; LIMIT {limit}')
    with (args.output/'manifest.tsv').open('w', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['dataset', 'query_id', 'format', 'semantic', 'limit', 'file'],
                                delimiter='\t', lineterminator='\n')
        writer.writeheader()
        writer.writerows(manifest)


if __name__ == '__main__':
    main()
