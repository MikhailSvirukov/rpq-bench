#!/usr/bin/env python3
"""Generate Wiki/YAGO/Pokec native-query files without contacting a database.

MillenniumDB v1.0.0 and PathFinder: ALL ACYCLIC, ALL TRAILS, ALL SHORTEST
WALKS. FalkorDB v6.2.1: native trail enumeration with an exact DFA predicate
for general RPQs, including inverses. One semantic per file; LIMIT 100000
caps the total paths returned by each query, not the paths per endpoint pair.
"""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re
import sys

from lagraph_io import readable_relation_type, quad_name, mapping, short_name

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / 'lagraph'))
import importlib.util
_spec = importlib.util.spec_from_file_location('rpq_query_compiler', REPO / 'lagraph/prepare_queries.py')
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
from pokec_workload import read_workload as read_pokec,sparql as pokec_sparql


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


def mql_expression(tree, typename=quad_name):
    op = tree[0]
    if op == 'label':
        uri, inverse = tree[1]
        return ('^' if inverse else '') + ':' + typename(uri)
    if op in ('/', '|'):
        return '(' + mql_expression(tree[1], typename) + op + mql_expression(tree[2], typename) + ')'
    return '(' + mql_expression(tree[1], typename) + ')' + op


def quoted(value):
    return json.dumps(value, ensure_ascii=False)


def mql(query, semantic):
    typename = quad_name
    mode = dict(simple='ALL ACYCLIC', trails='ALL TRAILS', shortest='ALL SHORTEST WALKS')[semantic]
    def node(name, value):
        return '(' + (quad_name(value) if value is not None else '?' + name) + ')'
    expression=mql_expression(query['tree'], typename)
    if 'bounds' in query:
        low,high=query['bounds']
        expression=':'+typename(query['bounded_label'])+f'{{{low},{high}}}'
    return (f'MATCH {node("source", query["source"])}=[{mode} ?path '
            f'{expression}]=>{node("target", query["target"])} RETURN ?path')


def falkor_node(query, name):
    value = query[name]
    properties = ''
    if value is not None:
        if 'vertex_ids' in query:
            properties = ' {id: ' + str(query['vertex_ids'][value]) + '}'
        else:
            properties = ' {iri: ' + quoted(value) + '}'
    return '(' + name + ':Vertex' + properties + ')'


def bind_vertex_ids(queries, path, prefix):
    """Stream a graph map, retaining only constants used in this workload."""
    needed = {q[key] for q in queries for key in ('source', 'target') if q[key] is not None}
    found = {}
    for ident, term in mapping(path):
        value = short_name(term, prefix)
        if value in needed:
            if value in found:
                raise ValueError(f'{path}: duplicate mapping for {value}')
            found[value] = ident
    missing = needed - found.keys()
    if missing:
        raise ValueError(f'{path}: missing query vertices: {sorted(missing)}')
    for query in queries:
        query['vertex_ids'] = found


def falkor_trails(query):
    if 'bounds' in query:
        low,high=query['bounds']
        relation=readable_relation_type(query['bounded_label'])
        return (f'MATCH p={falkor_node(query, "source")}'
                f'-[:{relation}*{low}..{high}]->(target:Vertex) RETURN DISTINCT p')
    native = falkor_chain(query)
    if native is not None:
        return native
    states, finals, transitions = base.make_automaton(query['tree'])
    steps = [dict(src=a, dst=b, rel=readable_relation_type(label), inv=reverse)
             for (a, (label, reverse)), b in sorted(transitions.items())]
    # Cypher map keys are bare identifiers; JSON booleans/quoted values are valid.
    transition_text = '[' + ','.join('{' + ','.join(k + ':' + quoted(v) for k, v in step.items()) + '}'
                                     for step in steps) + ']'
    types = '|'.join(sorted({step['rel'] for step in steps}))
    directions = {step['inv'] for step in steps}
    hop = f'-[:{types}*0..]-'
    if directions == {False}:
        hop += '>'
    elif directions == {True}:
        hop = '<' + hop
    fixed = []
    for name, value in [('source', query['source']), ('target', query['target'])]:
        if value is not None:
            fixed.append(falkor_node(query, name))
    # Binding the known endpoint first lets the planner start there; all paths
    # still run logically from source to target. A self-loop can match either
    # direction in the automaton, but the native trail itself is emitted once.
    binding = 'MATCH ' + ', '.join(fixed) + ' WITH ' + ','.join(
        name for name, value in [('source', query['source']), ('target', query['target'])] if value is not None) + ', '
    if not fixed:
        binding = 'WITH '
    edge = 'relationships(p)[i]'
    orientation = (f'((NOT tr.inv AND startNode({edge})=nodes(p)[i]) OR '
                   f'(tr.inv AND endNode({edge})=nodes(p)[i]))')
    acceptance = (
        'any(finalState IN reduce(active=[0], '
        'i IN CASE WHEN length(p)=0 THEN [] ELSE range(0,length(p)-1) END | '
        f'[nextState IN range(0,{states-1}) WHERE any(tr IN transitions WHERE '
        f'tr.src IN active AND tr.dst=nextState AND tr.rel=type({edge}) AND {orientation})]) '
        f'WHERE finalState IN {json.dumps(sorted(finals))})')
    return (binding + transition_text + ' AS transitions '
            f'MATCH p=(source:Vertex){hop}(target:Vertex) WHERE {acceptance} RETURN p')


def chain_parts(tree):
    """Exact Cypher chain when repetition is over a single-hop label union."""
    op = tree[0]
    if op == 'label':
        return [(set([tree[1]]), 1, 1)]
    if op == '/':
        left, right = chain_parts(tree[1]), chain_parts(tree[2])
        return left + right if left is not None and right is not None else None
    if op == '|':
        left, right = chain_parts(tree[1]), chain_parts(tree[2])
        if left and right and len(left) == len(right) == 1 and left[0][1:] == right[0][1:] == (1, 1):
            return [(left[0][0] | right[0][0], 1, 1)]
        return None
    inner = chain_parts(tree[1])
    if inner and len(inner) == 1 and inner[0][1:] == (1, 1):
        return [(inner[0][0], *{'*': (0, None), '+': (1, None), '?': (0, 1)}[op])]
    return None


def falkor_chain(query):
    parts = chain_parts(query['tree'])
    if parts is None or any(len({inverse for label, inverse in labels}) != 1 for labels, lo, hi in parts):
        return None
    # Consecutive repetitions of the same single-hop alphabet form a
    # contiguous length interval: e.g. R?/R? is exactly R*0..2.
    merged = []
    for labels, lo, hi in parts:
        if merged and merged[-1][0] == labels:
            prev, a, b = merged.pop()
            merged.append((prev, a + lo, None if b is None or hi is None else b + hi))
        else:
            merged.append((labels, lo, hi))
    parts = merged
    pattern = falkor_node(query, 'source')
    for i, (labels, lo, hi) in enumerate(parts):
        types = '|'.join(readable_relation_type(label) for label, inv in sorted(labels))
        repeat = '' if (lo, hi) == (1, 1) else f'*{lo}..{hi if hi is not None else ""}'
        edge = f'-[:{types}{repeat}]-'
        edge = '<' + edge if next(iter(labels))[1] else edge + '>'
        pattern += edge
        pattern += falkor_node(query, 'target') if i == len(parts) - 1 else '()'
    # Overlapping phases such as R*/R* can bind the same graph path through
    # several partitions. The requested result is a set of complete paths.
    seen, overlap = set(), False
    for labels, lo, hi in parts:
        current = {label for label, inverse in labels}
        overlap |= bool(seen & current)
        seen.update(current)
    # Falkor's per-segment trail check does not exclude reuse between anonymous
    # segments. Check physical edge IDs over the complete path when types overlap.
    guard = (' WHERE all(edge IN relationships(p) WHERE '
             'single(other IN relationships(p) WHERE id(other)=id(edge)))') if overlap else ''
    return 'MATCH p=' + pattern + guard + ' RETURN DISTINCT p'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--wiki', type=Path, default=Path(__file__).parent/'sources/wiki.tsv', help='number,SPARQL-triple lines')
    ap.add_argument('--yago', type=Path, default=Path(__file__).parent/'sources/yago.tsv', help='number,SPARQL-triple lines from la-rpq')
    ap.add_argument('--pokec',type=Path,default=Path(__file__).parent/'sources/pokec-pathfinder.txt',help='original PathFinder Pokec ALL TRAILS workload')
    ap.add_argument('--pokec-label',default='friend',help='label used by convert_pokec.py')
    ap.add_argument('--output', type=Path, required=True)
    ap.add_argument('--limit', type=int, default=100000, help='global path-result limit per query (default: 100000)')
    for dataset in ('wiki', 'yago', 'pokec'):
        ap.add_argument(f'--{dataset}-vertices', type=Path,
                        help='actual graph vertices.txt; bind Falkor constants by numeric id')
    engines = ap.add_mutually_exclusive_group()
    engines.add_argument('--falkor-only', action='store_true', help='generate only the three FalkorDB files')
    engines.add_argument('--mql-only', action='store_true', help='generate only MillenniumDB and PathFinder queries for a new readable-name import')
    args = ap.parse_args()
    if args.limit < 1:
        ap.error('--limit must be positive')
    if args.output.exists():
        ap.error('output already exists')
    def workload(path):
        result=[]
        for line in path.read_text().splitlines():
            if line.strip():
                ident,raw=line.split(',',1)
                result.append(parse_query(ident,raw))
        if len({q['id'] for q in result}) != len(result):
            raise ValueError(f'{path}: duplicate query IDs')
        return result
    wiki,yago=workload(args.wiki),workload(args.yago)
    pokec=[]
    for row in read_pokec(args.pokec):
        query=parse_query(row['id'],pokec_sparql(row,args.pokec_label))
        query.update(bounds=(row['lower'],row['upper']),bounded_label=args.pokec_label)
        pokec.append(query)
    for name, queries, prefix in [('wiki', wiki, 'http://www.wikidata.org/entity/'),
                                  ('yago', yago, 'http://yago-knowledge.org/resource/'),
                                  ('pokec', pokec, '')]:
        if args.mql_only:
            continue
        vertices = getattr(args, name + '_vertices')
        if vertices is not None:
            print(f'Reading {name} vertex constants from {vertices}', flush=True)
            bind_vertex_ids(queries, vertices, prefix)
        else:
            print(f'{name}: no vertex map supplied; Falkor constants use the iri property', file=sys.stderr)
    args.output.mkdir(parents=True)
    manifest = []
    selected = ['millenniumdb', 'pathfinder', 'falkordb']
    if args.falkor_only:
        selected = ['falkordb']
    elif args.mql_only:
        selected = ['millenniumdb', 'pathfinder']
    for engine in selected:
        folder = args.output / engine
        folder.mkdir()
        for name, workload in [('wiki', wiki), ('yago', yago),('pokec',pokec)]:
            semantics = ['trails'] if engine == 'falkordb' else ['simple', 'trails', 'shortest']
            for semantic in semantics:
                suffix = dict(simple='all-acyclic', trails='all-trails', shortest='all-shortest')[semantic]
                extension = 'cypher' if engine == 'falkordb' else 'mql'
                filename = f'{name}-{suffix}.{extension}'
                with (folder / filename).open('w') as f:
                    for query in workload:
                        text = falkor_trails(query) if engine == 'falkordb' else mql(query, semantic)
                        text += f' LIMIT {args.limit}'
                        if '\t' in text or '\n' in text:
                            raise ValueError('query must fit one numbered line')
                        implementation = ('native-pattern' if 'bounds' in query or falkor_chain(query) is not None else 'native-trails-with-dfa-filter') if engine == 'falkordb' else 'native'
                        f.write(f'{query["id"]},{text}\n')
                        manifest.append(dict(engine=engine, dataset=name, semantic=semantic,
                                             query_id=query['id'], implementation=implementation,
                                             file=f'{engine}/{filename}'))
                print(engine, name, semantic, len(workload), 'queries; LIMIT', args.limit)
    with (args.output / 'manifest.tsv').open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=['engine', 'dataset', 'semantic', 'query_id', 'implementation', 'file'],
                                delimiter='\t', lineterminator='\n')
        writer.writeheader(); writer.writerows(manifest)


if __name__ == '__main__':
    main()
