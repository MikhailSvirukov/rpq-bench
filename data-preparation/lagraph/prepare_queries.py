#!/usr/bin/env python3
"""Convert SPARQL path triples to the LAGraph RPQ benchmark input format.

Example:
  python3 prepare_rpq_queries.py paths.tsv --vertices vertex.txt --edges edges.txt --output wikidata

Fixed endpoints may be IRIs or RDF literals such as "wiktionary".
Mapping rows may be '<URI> ID' or 'ID <URI>'; IDs must be positive and
one-based, as in the graph matrices. Only required mapping entries are kept
in memory. Namespace prefixes are read from a neighbouring format.json;
only those exact prefixes are shortened. --local-names supports old maps such as '<P31> 62': it removes
URI prefixes through the final '/', exactly as the old deprefix-sparql tool.
It must only be used with a graph converted using the same convention.

Supported path operators: /, |, *, +, ?, ^, parentheses. In this query export,
<%http://...> denotes an inverse label and becomes a negative label ID.
The generated automata have no epsilon transitions and are deterministic.
Query directory numbers are original challenge IDs or TSV physical line numbers.
Queries with both endpoints fixed or both variable are listed as skipped.

Missing mappings are errors unless --skip-missing is explicitly supplied.
The output directory must not already exist. No graph execution is performed.
"""

import argparse
from collections import defaultdict, deque
import csv
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile


class PathParser:
    def __init__(self, text):
        self.tokens = []
        position = 0
        for match in re.finditer(r'<[^<>]+>|[/|*+?()^]|\s+', text):
            if match.start() != position:
                raise ValueError(f'unsupported path syntax at {text[position:]!r}')
            if not match.group().isspace():
                self.tokens.append(match.group())
            position = match.end()
        if position != len(text):
            raise ValueError(f'unsupported path syntax at {text[position:]!r}')
        self.position = 0

    def take(self, token):
        if self.position < len(self.tokens) and self.tokens[self.position] == token:
            self.position += 1
            return True
        return False

    def parse(self):
        result = self.union()
        if self.position != len(self.tokens):
            raise ValueError(f'unexpected token {self.tokens[self.position]!r}')
        return result

    def union(self):
        result = self.sequence()
        while self.take('|'):
            result = ('|', result, self.sequence())
        return result

    def sequence(self):
        result = self.repeat()
        while self.take('/'):
            result = ('/', result, self.repeat())
        return result

    def repeat(self):
        flip = False
        while self.take('^'):
            flip = not flip
        result = self.atom()
        return invert(result) if flip else result

    def atom(self):
        if self.take('('):
            result = self.union()
            if not self.take(')'):
                raise ValueError('missing closing parenthesis')
        elif self.position < len(self.tokens) and self.tokens[self.position].startswith('<'):
            uri = self.tokens[self.position][1:-1]
            self.position += 1
            inverse = uri.startswith('%')
            uri = uri[1:] if inverse else uri
            result = ('label', (uri, inverse))
        else:
            raise ValueError('expected an IRI or parenthesized path')
        while self.position < len(self.tokens) and self.tokens[self.position] in ('*', '+', '?'):
            operator = self.tokens[self.position]
            self.position += 1
            result = (operator, result)
        return result


def invert(tree):
    if tree[0] == 'label':
        return ('label', (tree[1][0], not tree[1][1]))
    if tree[0] == '/':
        return ('/', invert(tree[2]), invert(tree[1]))
    return (tree[0], *(invert(child) for child in tree[1:]))


def make_automaton(tree):
    """Thompson epsilon-NFA, subset construction, then DFA minimization."""
    epsilon, edges = defaultdict(set), defaultdict(lambda: defaultdict(set))
    count = 0

    def build(node):
        nonlocal count
        start, end = count, count + 1
        count += 2
        operator = node[0]
        if operator == 'label':
            edges[start][node[1]].add(end)
        elif operator in ('/', '|'):
            a, b = build(node[1])
            c, d = build(node[2])
            if operator == '/':
                epsilon[start].add(a)
                epsilon[b].add(c)
                epsilon[d].add(end)
            else:
                epsilon[start].update((a, c))
                epsilon[b].add(end)
                epsilon[d].add(end)
        else:
            a, b = build(node[1])
            epsilon[start].add(a)
            epsilon[b].add(end)
            if operator in ('*', '?'):
                epsilon[start].add(end)
            if operator in ('*', '+'):
                epsilon[b].add(a)
        return start, end

    start, final = build(tree)

    def closure(states):
        result = set(states)
        pending = list(result)
        while pending:
            for target in epsilon[pending.pop()]:
                if target not in result:
                    result.add(target)
                    pending.append(target)
        return frozenset(result)

    subsets = [closure((start,))]
    indices = {subsets[0]: 0}
    transitions, finals = {}, set()
    for state, subset in enumerate(subsets):
        if final in subset:
            finals.add(state)
        targets = defaultdict(set)
        for source in subset:
            for label, destinations in edges[source].items():
                targets[label].update(destinations)
        for label in sorted(targets):
            destination = closure(targets[label])
            if destination not in indices:
                indices[destination] = len(subsets)
                subsets.append(destination)
            transitions[state, label] = indices[destination]

    alphabet = sorted({label for _, label in transitions})
    groups = [int(state in finals) for state in range(len(subsets))]
    while True:
        signatures, refined = {}, []
        for state in range(len(subsets)):
            signature = (groups[state], tuple(groups[transitions[state, label]]
                if (state, label) in transitions else -1 for label in alphabet))
            refined.append(signatures.setdefault(signature, len(signatures)))
        if refined == groups:
            break
        groups = refined
    representatives = {group: state for state, group in enumerate(groups)}
    order = {groups[0]: 0}
    pending = deque((groups[0],))
    result = {}
    accepting = set()
    while pending:
        group = pending.popleft()
        state = representatives[group]
        if state in finals:
            accepting.add(order[group])
        for label in alphabet:
            if (state, label) not in transitions:
                continue
            target = groups[transitions[state, label]]
            if target not in order:
                order[target] = len(order)
                pending.append(target)
            result[order[group], label] = order[target]
    return len(order), accepting, result


def canonical(uri, local_names, prefix=None):
    uri = uri.strip()
    if uri.startswith('"'):
        return uri  # RDF literals are vertex keys too; never deprefix their text.
    if uri.startswith('<') and uri.endswith('>'):
        uri = uri[1:-1]
    if prefix is not None:
        return uri[len(prefix):] if prefix and uri.startswith(prefix) else uri
    return uri.rsplit('/', 1)[-1] if local_names else uri


def read_mapping(path, required, local_names, kind='entity'):
    """Stream the map; do not load millions of unrelated graph vertices."""
    if not required:
        return {}
    if path is None:
        raise ValueError('fixed endpoints require --vertices')
    metadata = path.parent/'format.json'
    if not metadata.exists() and path.parent.name == 'graph':
        metadata = path.parent.parent/'format.json'
    info = json.loads(metadata.read_text()) if metadata.exists() else {}
    prefix = info.get(kind+'_uri_prefix')
    wanted = {canonical(uri, local_names, prefix) for uri in required}
    result, ids = {}, {}
    with path.open(encoding='utf-8-sig') as stream:
        for number, line in enumerate(stream, 1):
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            # Prefer URI ID, matching nt-to-mm. Also accept its swapped form.
            parts = line.rsplit(maxsplit=1)
            if len(parts) == 2 and parts[1].isascii() and parts[1].isdecimal():
                uri, value = parts[0], int(parts[1])
            else:
                parts = line.split(maxsplit=1)
                if len(parts) != 2 or not parts[0].isascii() or not parts[0].isdecimal():
                    raise ValueError(f'{path}:{number}: expected URI ID or ID URI')
                value, uri = int(parts[0]), parts[1]
            if not 1 <= value <= 2**63 - 1:
                raise ValueError(f'{path}:{number}: ID must be a positive one-based integer')
            key = canonical(uri, local_names, prefix)
            if key not in wanted:
                continue
            if key in result and result[key] != value:
                raise ValueError(f'{path}:{number}: conflicting IDs for {key!r}')
            if value in ids and ids[value] != key:
                raise ValueError(f'{path}:{number}: ID {value} belongs to multiple required URIs')
            result[key] = value
            ids[value] = key
    return {uri: result[canonical(uri, local_names, prefix)] for uri in required
            if canonical(uri, local_names, prefix) in result}


def read_queries(path):
    queries = []
    with path.open(encoding='utf-8-sig') as stream:
        for number, raw in enumerate(stream, 1):
            text = raw.strip()
            if not text:
                continue
            original_number = number
            numbered = re.match(r'^([0-9]+),(.*)$', text)
            if numbered:
                number, text = int(numbered[1]), numbered[2].strip()
            if any(q['number'] == number for q in queries):
                raise ValueError(f'{path}:{original_number}: duplicate query ID {number}')
            endpoint = r'(?:\?[^\s]+|<[^<>]+>|"(?:[^"\\]|\\.)*"(?:@[A-Za-z0-9-]+|\^\^<[^<>]+>)?)'
            match = re.fullmatch(f'({endpoint})\\s+(.+?)\\s+({endpoint})', text)
            if not match:
                raise ValueError(f'{path}:{number}: expected source path destination')
            source, expression, destination = match.groups()
            query = dict(number=number, raw=text, source=source, destination=destination)
            if source.startswith('?') == destination.startswith('?'):
                query['status'] = 'skipped_any_any' if source.startswith('?') else 'skipped_fixed_both'
            else:
                try:
                    query['automaton'] = make_automaton(PathParser(expression).parse())
                except ValueError as error:
                    raise ValueError(f'{path}:{number}: {error}') from error
                query['status'] = 'ready'
            queries.append(query)
    if not queries:
        raise ValueError(f'{path}: no queries')
    return queries


def convert(args):
    if args.output.exists():
        raise ValueError(f'output already exists: {args.output}')
    queries = read_queries(args.queries)
    ready = [query for query in queries if query['status'] == 'ready']
    vertices = {endpoint for query in ready for endpoint in (query['source'], query['destination'])
                if not endpoint.startswith('?')}
    labels = {label[0] for query in ready for _, label in query['automaton'][2]}
    vertex_ids = read_mapping(args.vertices, vertices, args.local_names)
    edge_ids = read_mapping(args.edges, labels, args.local_names, 'predicate')
    missing = set()
    for query in ready:
        absent = [f'vertex {endpoint}' for endpoint in (query['source'], query['destination'])
                  if not endpoint.startswith('?') and endpoint not in vertex_ids]
        absent += [f'label <{uri}>' for uri in sorted({label[0] for _, label in query['automaton'][2]})
                   if uri not in edge_ids]
        query['reason'] = '; '.join(absent)
        if absent:
            query['status'] = 'skipped_missing_mapping'
            missing.update(absent)
    if missing and not args.skip_missing:
        raise ValueError('missing mappings (no output written):\n  ' + '\n  '.join(sorted(missing)) +
                         '\nUse maps matching the graph, --local-names for deprefixed maps, or '
                         '--skip-missing to explicitly omit affected queries.')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f'.{args.output.name}-', dir=args.output.parent))
    summary = defaultdict(int)
    try:
        with (temporary / 'manifest.tsv').open('w', encoding='utf-8', newline='') as stream:
            manifest = csv.writer(stream, delimiter='\t', lineterminator='\n')
            manifest.writerow(('query', 'status', 'source', 'destination', 'reason'))
            for query in queries:
                status = query['status']
                summary[status] += 1
                manifest.writerow((query['number'], status, query['source'], query['destination'],
                                   query.get('reason', '')))
                if status != 'ready':
                    continue
                folder = temporary / str(query['number'])
                folder.mkdir()
                states, finals, transitions = query['automaton']
                matrices = defaultdict(set)
                for (source, (uri, inverse)), destination in transitions.items():
                    label = edge_ids[uri] * (-1 if inverse else 1)
                    matrices[label].add((source + 1, destination + 1))
                # Mapping aliases may collapse different URI spellings of the same
                # relation; union their transitions rather than overwriting files.
                source = 0 if query['source'].startswith('?') else vertex_ids[query['source']]
                destination = 0 if query['destination'].startswith('?') else vertex_ids[query['destination']]
                label_ids = sorted(matrices, key=lambda label: (abs(label), label < 0))
                lines = [f'{source} {destination}', '1 1',
                         ' '.join(map(str, (len(finals), *(state + 1 for state in sorted(finals))))),
                         ' '.join(map(str, (len(label_ids), *label_ids)))]
                (folder / 'meta.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
                (folder / 'raw.txt').write_text(query['raw'] + '\n', encoding='utf-8')
                for label in label_ids:
                    pairs = sorted(matrices[label])
                    header = ('%%MatrixMarket matrix coordinate pattern general\n'
                              '%%GraphBLAS type bool\n' + f'{states} {states} {len(pairs)}\n')
                    (folder / f'{label}.txt').write_text(header + ''.join(
                        f'{a} {b}\n' for a, b in pairs), encoding='utf-8')
        report = dict(input=str(args.queries.resolve()), total=len(queries),
                      local_names=args.local_names, **summary)
        (temporary / 'summary.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
        temporary.rename(args.output)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('queries', type=Path, help='one source path destination triple per line')
    parser.add_argument('--vertices', type=Path, help='vertex RDF-term/ID map; required for fixed endpoints')
    parser.add_argument('--edges', type=Path, required=True, help='label URI/ID map')
    parser.add_argument('--output', type=Path, required=True, help='new directory for the prepared queries')
    parser.add_argument('--local-names', action='store_true', help='match maps deprefixed through the last slash')
    parser.add_argument('--skip-missing', action='store_true', help='explicitly skip queries with missing IDs and report them')
    args = parser.parse_args()
    try:
        report = convert(args)
    except (OSError, ValueError, RecursionError) as error:
        parser.exit(1, f'conversion: {error}\n')
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
