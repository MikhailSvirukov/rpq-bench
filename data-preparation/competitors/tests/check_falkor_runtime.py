#!/usr/bin/env python3
"""Check generated queries in a running disposable Docker FalkorDB container.

Example: python3 check_falkor_runtime.py --container NAME --queries ../queries
Creates and deletes its own graph; never touches the user's graphs.
Requires Docker and redis-cli inside the container, no Python dependencies.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_queries as queries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--container', required=True)
    parser.add_argument('--queries', type=Path, required=True)
    args = parser.parse_args()
    graph = 'rpq_check_' + uuid.uuid4().hex

    def command(*parts):
        proc = subprocess.run(['docker', 'exec', args.container, 'redis-cli', '--json', *parts],
                              check=True, capture_output=True, text=True, timeout=30)
        result = json.loads(proc.stdout)
        if isinstance(result, dict) and 'error' in result:
            raise AssertionError((parts, result))
        return result

    def run(text):
        return command('GRAPH.QUERY', graph, text)

    edges = [(0,'P31',0), (0,'P279',1), (1,'P279',0), (1,'P31',2),
             (0,'P31',1), (2,'P31',0), (2,'P131',3), (3,'P279',3)]
    nodes = ', '.join(f'(v{i}:Vertex {{id:{97+i}}})' for i in range(5))
    relationships = ', '.join(f'(v{a})-[:{label} {{test_id:{i}}}]->(v{b})'
                               for i,(a,label,b) in enumerate(edges))
    try:
        run('CREATE ' + nodes + ', ' + relationships)
        checked = 0
        for path in sorted((args.queries/'falkordb').glob('*.cypher')):
            for line in path.read_text().splitlines():
                ident, text = line.split(',', 1)
                command('GRAPH.EXPLAIN', graph, text)
                checked += 1
        assert checked > 0, 'No FalkorDB query files found'
        print(f'Parsed and planned {checked} workload statements.')

        expressions = ['<P31>*', '<P31>/<P279>*/<P31>*', '<P31>?/<P31>?',
                       '^(<P31>/<P279>)', '(<P31>/<P279>)*',
                       '(<P31>|^<P279>)*', '(<P31>/<P279>|<P279>)*', '<P31>*/<P279>*', '<P999999>*', '<P999999>?']
        cases = 0
        for expression in expressions:
            for source, target in [(97,None), (None,99), (None,None)]:
                query = queries.parse_query('test', '?s ' + expression + ' ?t')
                query.update(source=str(source) if source is not None else None,
                             target=str(target) if target is not None else None,
                             vertex_ids={str(i):i for i in range(97,102)})
                statement = queries.falkor_trails(query)
                prefix, returning = statement.rsplit(' RETURN ',1)
                distinct = 'DISTINCT ' if returning.startswith('DISTINCT ') else ''
                result = run(prefix + ' RETURN ' + distinct +
                    '[v IN nodes(p) | v.id], [e IN relationships(p) | e.test_id] LIMIT 100000')
                actual_rows = result[1]
                actual = {(tuple(json.loads(row[0]) if isinstance(row[0],str) else row[0]),
                           tuple(json.loads(row[1]) if isinstance(row[1],str) else row[1])) for row in actual_rows}
                _, finals, transitions = queries.base.make_automaton(query['tree'])
                expected = set()

                def visit(vertex, states, visited_nodes, used):
                    if states & finals and (target is None or vertex + 97 == target):
                        expected.add((tuple(v+97 for v in visited_nodes), tuple(used)))
                    for i,(a,label,b) in enumerate(edges):
                        if i in used:
                            continue
                        # A loop supports either orientation of its label.
                        moves = []
                        if a == vertex:
                            moves.append((b,False))
                        if b == vertex:
                            moves.append((a,True))
                        for end in {m[0] for m in moves}:
                            next_states = {transitions[(state,('http://www.wikidata.org/prop/direct/'+label,inv))]
                                for state in states for v,inv in moves if v == end
                                and (state,('http://www.wikidata.org/prop/direct/'+label,inv)) in transitions}
                            if next_states:
                                visit(end, next_states, visited_nodes+[end], used+[i])
                for start in range(5):
                    if source is None or start+97 == source:
                        visit(start, {0}, [start], [])
                assert actual == expected, (expression,source,target, 'extra',actual-expected,'missing',expected-actual)
                assert len(actual_rows) == len(actual), (expression, 'duplicate full paths')
                cases += 1
        print(f'Exact results match independent trail enumeration in {cases} cases (loops, reverse edges, repeated vertices, zero length, fixed source/destination and any-any).')
    finally:
        command('GRAPH.DELETE', graph)


if __name__ == '__main__':
    main()
